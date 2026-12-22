"""Closed-form pleasure and sleep crossing.

Rates are constant on one fact span. Threshold times are quotients.
The earliest crossing splits the span; the remainder is recomputed
with the new state. There is no per-minute tick.
"""

from __future__ import annotations

import math

from engine.errors import EngineError
from engine.params import PARAM_MAX, PARAM_MIN
from engine.schema import nonempty_text, require_list, require_object
from engine import config as config_mod
from engine.willingness import _fatigue_parts, _libido_parts


def stimulus_rates():
    rates = config_mod.current().get("stimulus_rates") or {}
    return rates if isinstance(rates, dict) else {}


def deep_kinds():
    return frozenset(config_mod.current().get("deep_kinds") or [])


MULTI_WEIGHTS = (1.0, 0.5, 0.3)
SLEEP_PLEASURE = 0.9
REFRACTORY = 0.5
SHAME_GAIN_PER_POINT = 0.01  # v2.1: shame boosts sensitivity, x(1+shame*0.01)
SHAME_GAIN_PER_POINT_LEGACY = 0.02  # pre-v2.1 segments recompute as generated
ALERT_GAIN_PER_POINT_LEGACY = 0.02
PLEASURE_DECAY = 5.0
SLEEP_RECOVER = 5.0
TOUCH_SLEEP = 5.0
DEEP_SLEEP = 0.5
PEAK_LEVEL = 100.0
PEAK_RESET = 20.0
INTERRUPT_LEVEL = 80.0
CLAIM_KINDS = (
    "no_wake",
    "no_peak",
    "asleep_throughout",
    "wake_at",
    "peak_at",
    "phenomena_ack",
)
STIMULUS_FACT_KEYS = (
    "duration_min",
    "asleep",
    "channels",
    "stimulus",
    "channel",
    "offset_min",
    "scene_tension",
    "track_developed",
)
CHANNEL_KEYS = ("stimulus", "channel")
CLAIM_KEYS = ("id", "kind", "subject", "through_min", "at_min", "fact_id")

# Sleep-state phenomena: for a stimulus span the subject sleeps
# through, the calculator reads the span pleasure peak, sleep depth,
# and stock libido, then returns one of two pack-labelled reflex
# families (config.phenomena). Deep sleep pushes the clinging-family
# threshold one band up; high stock libido pulls it one band down.
PHENOMENA_DEEP_SLEEP = 60
PHENOMENA_LIBIDO_ADVANCE = 80

F_PLEASURE_GAIN = "pleasure/min = base rate x channel sensitivity (initial) x (1+shame*0.01) x (1+0.5*(scene tension/100)^2) x libido band factor x fatigue band factor; x0.9 asleep, x0.5 refractory"
F_PLEASURE_GAIN_LEGACY = "pleasure/min = base rate x channel sensitivity x (1+shame*0.02) x libido band factor x fatigue band factor x (1+alertness*0.02); x0.9 asleep, x0.5 refractory (legacy)"
F_SHAME_BEAT = "shame {delta}: per-beat booking beat {grain} ({parts}) scene {scene} x{scene_factor}{insider_part}"

# Per-beat shame accounting: a beat increment is its top three act
# values weighted 1 / 0.5 / 0.3, times a scene factor, times an
# insider discount when the top act was done by an insider. Act
# values and scene factors are pack data (config.shame_act_values /
# config.shame_scene_factors).
def shame_act_values():
    values = config_mod.current().get("shame_act_values") or {}
    return values if isinstance(values, dict) else {}


def shame_scene_factors():
    values = config_mod.current().get("shame_scene_factors") or {}
    return values if isinstance(values, dict) else {}


SHAME_BEAT_WEIGHTS = (1.0, 0.5, 0.3)
SHAME_INSIDER_DISCOUNT = 0.5
# An insider is someone the subject herself acknowledges as intimate:
# the protagonist directed pairs cell toward the actor at or above this intimacy
# (the willingness intimacy term's neutral point). It is deliberately
# NOT the settlement witness set built from prior contact facts —
# repeated forced contact never makes a stranger an insider.
SHAME_INSIDER_MIN_INTIMACY = 50
SHAME_EVENT_KEYS = ("id", "subject", "actor", "grain", "acts", "scene")
# Perception gate: a declaration may carry
# `perceived` — whether the subject perceived the beat's acts at the
# time. Absent means perceived (every pre-gate filing). An event the
# subject did not perceive books nothing: no trajectory step, no
# params row, and it never reaches the willingness shame term or the
# pleasure gain correction. There is no pending ledger and no
# discovery-time booking. `check_shame_perception` cross-checks a
# perceived=true declaration against the computed sleep spans.
SHAME_EVENT_OPTIONAL_KEYS = ("perceived", "coordinate", "s_rung")
F_PLEASURE_DECAY = "pleasure -5/min: decays to 0 when stimulus stops"
F_PLEASURE_RESET = "pleasure =100: peak resets to 20"
F_SLEEP_TOUCH = "sleepiness drain = sensitivity x 5/min: touch-class stimulus"
F_SLEEP_DEEP = "sleepiness drain = sensitivity x 0.5/min: deep-contact stimulus"
F_SLEEP_RECOVER = "sleepiness +5/min: recovers in sleep once touching stops, up to segment-initial sleepiness"
F_SLEEP_WAKE = "sleepiness =0: wakes necessarily"

EPS = 1e-9
MAX_SPLITS = 64
AT_TOL = 1e-6


def needs_compute(facts, claims):
    """True when close must run the calculator and the claim gate."""
    if claims:
        return True
    for fact in facts or []:
        if isinstance(fact, dict) and fact.get("type") == "stimulus":
            return True
    return False


def validate_claims(claims, known_ids, what="claims"):
    """Shape-check claim rows. Error code: invalid_claim."""
    code = "invalid_claim"
    if claims is None:
        return []
    rows = require_list(claims, what, code=code)
    known = set(str(item) for item in known_ids)
    seen = set()
    cleaned = []
    for i, row in enumerate(rows):
        label = "%s[%s]" % (what, i)
        require_object(row, label, code=code)
        extra = [key for key in row if key not in CLAIM_KEYS]
        if extra:
            raise EngineError(code, "%s unknown keys: %s" % (label, ", ".join(extra)))
        cid = nonempty_text(row.get("id"), "%s.id" % label, code=code)
        if cid in seen:
            raise EngineError(code, "duplicate claim id %s" % cid)
        seen.add(cid)
        kind = row.get("kind")
        if kind not in CLAIM_KINDS:
            raise EngineError(code, "%s.kind is not a claim enum" % label)
        subject = nonempty_text(row.get("subject"), "%s.subject" % label, code=code)
        if subject not in known:
            raise EngineError(code, "%s.subject is not a character id" % label)
        item = {"id": cid, "kind": kind, "subject": subject}
        if kind == "phenomena_ack":
            if "at_min" in row or "through_min" in row:
                raise EngineError(
                    code, "%s at_min/through_min are not used by phenomena_ack" % label
                )
            item["fact_id"] = nonempty_text(
                row.get("fact_id"), "%s.fact_id" % label, code=code
            )
            cleaned.append(item)
            continue
        if "fact_id" in row:
            raise EngineError(
                code, "%s.fact_id is only used by phenomena_ack" % label
            )
        if kind in ("wake_at", "peak_at"):
            item["at_min"] = _require_number(
                row.get("at_min"), "%s.at_min" % label, code, minimum=0
            )
        else:
            if "at_min" in row:
                raise EngineError(code, "%s.at_min is not used by %s" % (label, kind))
            if "through_min" in row:
                item["through_min"] = _require_number(
                    row.get("through_min"),
                    "%s.through_min" % label,
                    code,
                    minimum=0,
                )
        cleaned.append(item)
    return cleaned


def validate_stimulus_channels(fact, label, code="invalid_fact"):
    """Return the channel list for a stimulus fact (possibly empty)."""
    if "channels" in fact:
        rows = require_list(fact.get("channels"), "%s.channels" % label, code=code)
        channels = [_validate_channel(row, "%s.channels[%s]" % (label, i), code) for i, row in enumerate(rows)]
        if "stimulus" in fact or "channel" in fact:
            raise EngineError(
                code,
                "%s uses channels, so stimulus/channel at the top level are not allowed" % label,
            )
        return channels
    if "stimulus" in fact or "channel" in fact:
        return [
            _validate_channel(
                {"stimulus": fact.get("stimulus"), "channel": fact.get("channel")},
                label,
                code,
            )
        ]
    raise EngineError(code, "%s needs channels, or stimulus and channel" % label)


def compute_sequence(
    facts, characters, personal, claims=None, shame_events=None,
    pairs_state=None, grain_windows=None, param_version="2.1",
):
    # param_version "2.1" = new regime; anything else (incl. None,
    # segments opened before the v2.1 stamp existed) recomputes
    # under the pre-v2.1 formula the segment was generated with:
    # shame x(1+shame*0.02), alertness in gain, no channel grouping,
    # no scene-tension factor, intimacy-based shame insider.
    legacy = param_version not in ("2.1", "2.2")
    """Run closed-form spans for every stimulus fact.

    `personal` is the engine-owned current map (id → state). Missing
    currents start at pleasure 0 and the character's current sleepiness, or
    the sleepiness baseline when no state file exists.

    `shame_events` (validated per-beat shame declarations) produce a
    per-subject shame trajectory plus one params record per beat; a
    subject's pleasure spans are then gained at the shame the protagonist carries
    at the start of the grain each span falls in (`grain_windows` =
    [(grain, start_min, end_min)] relative to the segment start).
    Without grain windows the segment-start shame applies throughout,
    the pre-existing behaviour.
    """
    claims = list(claims or [])
    start_values = {}
    for subject, state_file in (personal or {}).items():
        current = _current_map(state_file)
        start_values[str(subject)] = int(current.get("shame") or 0)
    trajectory, shame_records = shame_trajectory(
        shame_events, start_values, pairs_state, legacy=legacy
    )
    by_subject = _group_stimulus(facts)
    events = []
    spans = []
    derived = []
    phenomena = []
    records = []
    conflicts = []
    finals = {}
    seen_ids = set()
    for fact in facts or []:
        if isinstance(fact, dict) and fact.get("id"):
            seen_ids.add(str(fact["id"]))
    for subject, rows in by_subject.items():
        character = (characters or {}).get(subject) or {}
        state_file = (personal or {}).get(subject) if personal else None
        factor_at = None
        traj_row = trajectory.get(subject)
        if traj_row is not None and grain_windows:
            def factor_at(offset, row=traj_row):
                grain = _grain_at_offset(grain_windows, offset)
                value = (
                    shame_value_at(row, grain)
                    if grain is not None
                    else row["start"]
                )
                per = (SHAME_GAIN_PER_POINT_LEGACY if legacy
                       else SHAME_GAIN_PER_POINT)
                return 1.0 + float(value) * per

        result = _compute_subject(
            subject, rows, character, state_file, seen_ids,
            shame_factor_at=factor_at, legacy=legacy,
        )
        events.extend(result["events"])
        spans.extend(result["spans"])
        derived.extend(result["derived"])
        phenomena.extend(result["phenomena"])
        records.extend(result["records"])
        conflicts.extend(result["conflicts"])
        finals[subject] = result["final"]
        seen_ids.update(item["id"] for item in result["derived"])
    records.extend(shame_records)
    claim_rows = _check_claims(claims, events, by_subject, finals, phenomena)
    findings = [item for item in conflicts if not item.get("passed", False)]
    findings.extend(item for item in claim_rows if not item["passed"])
    passed = not findings
    return {
        "events": events,
        "spans": spans,
        "derived": derived,
        "phenomena": phenomena,
        "records": records,
        "claims": claim_rows,
        "findings": findings,
        "passed": passed,
        "finals": finals,
        "shame": trajectory,
    }


def precheck_detail(result):
    """One-line detail for `precheck_failed`."""
    parts = []
    for item in result.get("findings") or []:
        cid = item.get("claim_id") or item.get("id") or item.get("kind")
        parts.append("%s: %s" % (cid, item.get("detail") or "failed"))
    if not parts:
        return "precheck failed"
    return "; ".join(parts)


def subject_forms():
    forms = config_mod.current().get("subject_forms") or []
    return tuple(str(f) for f in forms) or ("form_a",)


def infer_subject_form(character):
    """Character-declared opaque subject form, else first configured form."""
    if isinstance(character, dict):
        form = character.get("subject_form")
        if form in subject_forms():
            return str(form)
        params = character.get("params")
        if isinstance(params, dict) and params.get("subject_form") in subject_forms():
            return str(params["subject_form"])
    return subject_forms()[0]


def _validate_channel(row, label, code):
    require_object(row, label, code=code)
    extra = [key for key in row if key not in CHANNEL_KEYS]
    if extra:
        raise EngineError(code, "%s unknown keys: %s" % (label, ", ".join(extra)))
    kind = row.get("stimulus")
    if kind not in stimulus_rates():
        raise EngineError(code, "%s.stimulus is not a stimulus enum" % label)
    channel = nonempty_text(row.get("channel"), "%s.channel" % label, code=code)
    return {"stimulus": kind, "channel": channel}


def _group_stimulus(facts):
    grouped = {}
    for fact in facts or []:
        if not isinstance(fact, dict) or fact.get("type") != "stimulus":
            continue
        grouped.setdefault(str(fact["subject"]), []).append(fact)
    return grouped


def _compute_subject(subject, facts, character, state_file, seen_ids, shame_factor_at=None, legacy=False):
    sensitivity = _sensitivity(character)
    current = _current_map(state_file)
    shame_factor = _shame_factor(current, legacy=legacy)
    gain_factor = _gain_factor(current, legacy=legacy)
    gain_formula = F_PLEASURE_GAIN_LEGACY if legacy else F_PLEASURE_GAIN
    pleasure = float(current.get("pleasure") or 0)
    sleep = float(current.get("sleepiness") or 0)
    onset = sleep
    refractory = False
    cursor = 0.0
    events = []
    spans = []
    derived = []
    records = []
    conflicts = []
    booked_p = _round_param(pleasure)
    booked_s = _round_param(sleep)
    subject_form = None
    for fact in facts:
        if fact.get("subject_form") in subject_forms():
            subject_form = fact["subject_form"]
    if subject_form is None:
        subject_form = infer_subject_form(character)

    phenomena = []
    libido_value = current.get("libido")
    libido = (
        float(libido_value)
        if isinstance(libido_value, (int, float))
        and not isinstance(libido_value, bool)
        else 0.0
    )
    last_asleep = False
    for fact in facts:
        duration = float(fact["duration_min"])
        if "offset_min" in fact:
            start = float(fact["offset_min"])
            if start + EPS < cursor:
                raise EngineError(
                    "invalid_fact",
                    "stimulus %s overlaps the previous span" % fact["id"],
                )
        else:
            start = cursor
        if start > cursor + EPS:
            gap_out = _simulate_span(
                subject=subject,
                fact_id=fact["id"],
                channels=[],
                start=cursor,
                duration=start - cursor,
                state={
                    "pleasure": pleasure,
                    "sleep": sleep,
                    "asleep": False,
                    "onset": onset,
                    "refractory": refractory,
                },
                sensitivity=sensitivity,
                emit_events=False,
                shame_factor=(
                    shame_factor_at(cursor) if shame_factor_at else shame_factor
                ),
                gain_factor=gain_factor,
                legacy=legacy,
            )
            pleasure = gap_out["pleasure"]
            sleep = gap_out["sleep"]
            refractory = gap_out["refractory"]
            spans.extend(gap_out["spans"])

        intended_asleep = bool(fact["asleep"])
        channels = list(fact.get("channels") or [])
        if not legacy and fact.get("track_developed") is False:
            # v2.1: undeveloped track books no pleasure (pain label
            # only, derived for the cabin pack); duration still counts
            # toward development at close.
            from engine import config as _cfg
            _track_channel = (_cfg.current().get("development_track") or {}).get("channel")
            if _track_channel:
                channels = [c for c in channels if c.get("channel") != _track_channel]
        _require_channels(channels, sensitivity, fact["id"])
        if intended_asleep and sleep <= EPS:
            wake = _event("wake", subject, start, fact["id"], asleep=False, pleasure=pleasure, sleep=0.0)
            events.append(wake)
            sleep = 0.0
            intended_asleep = False
            booked_p, booked_s, extra = _book_values(
                subject, fact["id"], pleasure, 0.0, booked_p, booked_s, gain_formula, F_SLEEP_WAKE
            )
            records.extend(extra)
        if intended_asleep and onset <= EPS:
            onset = sleep
        state = {
            "pleasure": pleasure,
            "sleep": sleep,
            "asleep": intended_asleep,
            "onset": onset if intended_asleep else sleep,
            "refractory": refractory,
        }
        out = _simulate_span(
            subject=subject,
            fact_id=fact["id"],
            channels=channels,
            start=start,
            duration=duration,
            state=state,
            sensitivity=sensitivity,
            emit_events=True,
            shame_factor=(
                shame_factor_at(start) if shame_factor_at else shame_factor
            ),
            gain_factor=gain_factor,
            tension_factor=1.0 if legacy else _tension_factor(fact),
            legacy=legacy,
        )
        events.extend(out["events"])
        spans.extend(out["spans"])
        phen = _fact_sleep_phenomenon(
            fact["id"], subject, out["spans"], out["events"], libido
        )
        if phen is not None:
            phenomena.append(phen)
        for ev in out["events"]:
            if ev["kind"] == "peak":
                derived.append(_derived_peak(fact, subject, subject_form, seen_ids))
                seen_ids.add(derived[-1]["id"])
                formula_s = F_SLEEP_WAKE if ev.get("woke") else _sleep_formula(channels, intended_asleep)
                booked_p, booked_s, extra = _book_values(
                    subject, fact["id"], ev["pleasure"], ev["sleep"], booked_p, booked_s, F_PLEASURE_RESET, formula_s
                )
                records.extend(extra)
            elif ev["kind"] == "wake":
                booked_p, booked_s, extra = _book_values(
                    subject, fact["id"], ev["pleasure"], ev["sleep"], booked_p, booked_s, gain_formula, F_SLEEP_WAKE
                )
                records.extend(extra)
        pleasure = out["pleasure"]
        sleep = out["sleep"]
        refractory = out["refractory"]
        last_asleep = out["asleep"]
        peaked = any(ev["kind"] == "peak" for ev in out["events"])
        if channels and (not peaked) and pleasure + EPS >= INTERRUPT_LEVEL:
            derived.append(_derived_interrupt(fact, subject, seen_ids))
            seen_ids.add(derived[-1]["id"])
        formula_p = gain_formula if channels else F_PLEASURE_DECAY
        formula_s = _sleep_formula(channels, last_asleep)
        booked_p, booked_s, extra = _book_end(
            subject, fact["id"], pleasure, sleep, booked_p, booked_s, formula_p, formula_s
        )
        records.extend(extra)
        cursor = start + duration

    return {
        "events": events,
        "spans": spans,
        "derived": derived,
        "phenomena": phenomena,
        "records": _dedupe_records(records),
        "conflicts": conflicts,
        "final": {
            "pleasure": pleasure,
            "sleep": sleep,
            "asleep": last_asleep,
            "refractory": refractory,
            "end_min": cursor,
        },
    }


def _simulate_span(
    *,
    subject,
    fact_id,
    channels,
    start,
    duration,
    state,
    sensitivity,
    emit_events,
    shame_factor=1.0,
    gain_factor=1.0,
    tension_factor=1.0,
    legacy=False,
):
    pleasure = float(state["pleasure"])
    sleep = float(state["sleep"])
    asleep = bool(state["asleep"])
    onset = float(state["onset"])
    refractory = bool(state["refractory"])
    remaining = float(duration)
    t_abs = float(start)
    events = []
    spans = []
    splits = 0
    while remaining > EPS:
        splits += 1
        if splits > MAX_SPLITS:
            raise EngineError("invalid_fact", "stimulus %s did not settle" % fact_id)
        p_rate = _pleasure_rate(
            channels, sensitivity, asleep, refractory, pleasure,
            shame_factor, gain_factor, tension_factor, legacy=legacy,
        )
        s_rate = _sleep_rate(channels, sensitivity, asleep, sleep, onset)
        candidates = [("end", remaining)]
        if p_rate > EPS and pleasure < PEAK_LEVEL - EPS:
            candidates.append(("peak", (PEAK_LEVEL - pleasure) / p_rate))
        if p_rate < -EPS and pleasure > EPS:
            candidates.append(("floor", pleasure / (-p_rate)))
        if asleep and s_rate < -EPS and sleep > EPS:
            candidates.append(("wake", sleep / (-s_rate)))
        if asleep and s_rate > EPS and sleep + EPS < onset:
            candidates.append(("cap", (onset - sleep) / s_rate))
        kind, dt = _first_crossing(candidates, remaining)
        if dt < 0:
            dt = 0.0
        if dt > remaining:
            dt = remaining
        p0, s0 = pleasure, sleep
        pleasure = _clamp(pleasure + p_rate * dt)
        if asleep:
            sleep = _clamp(sleep + s_rate * dt)
            if s_rate > 0 and sleep > onset:
                sleep = onset
            if sleep < 0:
                sleep = 0.0
        spans.append(
            {
                "fact_id": fact_id,
                "subject": subject,
                "start_min": t_abs,
                "end_min": t_abs + dt,
                "pleasure_rate": p_rate,
                "sleep_rate": s_rate if asleep else 0.0,
                "asleep": asleep,
                "refractory": refractory,
                "pleasure_start": p0,
                "pleasure_end": pleasure,
                "sleep_start": s0,
                "sleep_end": sleep,
                "exit": kind,
            }
        )
        t_abs += dt
        remaining -= dt
        if kind == "peak":
            was_asleep = asleep
            pleasure = PEAK_RESET
            refractory = True
            woke = False
            if asleep:
                sleep = 0.0
                asleep = False
                woke = True
            if emit_events:
                events.append(
                    _event(
                        "peak",
                        subject,
                        t_abs,
                        fact_id,
                        asleep=was_asleep,
                        pleasure=pleasure,
                        sleep=sleep,
                        woke=woke,
                    )
                )
                if woke:
                    events.append(
                        _event(
                            "wake",
                            subject,
                            t_abs,
                            fact_id,
                            asleep=False,
                            pleasure=pleasure,
                            sleep=0.0,
                        )
                    )
            continue
        if kind == "wake":
            sleep = 0.0
            asleep = False
            if emit_events:
                events.append(
                    _event(
                        "wake",
                        subject,
                        t_abs,
                        fact_id,
                        asleep=False,
                        pleasure=pleasure,
                        sleep=0.0,
                    )
                )
            continue
        if kind in ("floor", "cap", "end"):
            if kind == "floor":
                pleasure = 0.0
            if kind == "cap":
                sleep = onset
            if kind == "end":
                break
            continue
        break
    return {
        "pleasure": pleasure,
        "sleep": sleep,
        "asleep": asleep,
        "refractory": refractory,
        "events": events,
        "spans": spans,
    }


def _first_crossing(candidates, remaining):
    """Return (kind, dt) for the earliest crossing inside the span.

    Peak beats wake on a tie so a sleep climax also wakes at that
    instant. Internal caps lose to emitted events at the same instant.
    """
    rank = {"peak": 0, "wake": 1, "floor": 2, "cap": 3, "end": 4}
    chosen = None
    for kind, raw in candidates:
        if raw is None:
            continue
        dt = float(raw)
        if dt < -EPS:
            continue
        if dt < 0:
            dt = 0.0
        if dt > remaining + EPS:
            continue
        if dt > remaining:
            dt = remaining
        item = (dt, rank[kind], kind)
        if chosen is None or item < chosen:
            chosen = item
    if chosen is None:
        return "end", remaining
    return chosen[2], chosen[0]


def _pleasure_rate(
    channels, sensitivity, asleep, refractory, pleasure,
    shame_factor=1.0, gain_factor=1.0, tension_factor=1.0,
    legacy=False,
):
    if not legacy:  # v2.1 surface-group core-wins; legacy ungrouped
        from engine.channels import group_channels
        channels = group_channels(channels)
    if not channels:
        if pleasure <= EPS:
            return 0.0
        return -PLEASURE_DECAY
    parts = []
    for channel in channels:
        base = float(stimulus_rates()[channel["stimulus"]])
        parts.append(base * float(sensitivity[channel["channel"]]))
    parts.sort(reverse=True)
    total = 0.0
    for rate, weight in zip(parts[:3], MULTI_WEIGHTS):
        total += rate * weight
    total *= shame_factor
    total *= tension_factor
    total *= gain_factor
    if asleep:
        total *= SLEEP_PLEASURE
    if refractory:
        total *= REFRACTORY
    return total


def _sleep_rate(channels, sensitivity, asleep, sleep, onset):
    if not asleep:
        return 0.0
    if channels:
        drain = 0.0
        for channel in channels:
            coeff = float(sensitivity[channel["channel"]])
            if channel["stimulus"] in deep_kinds():
                drain += coeff * DEEP_SLEEP
            else:
                drain += coeff * TOUCH_SLEEP
        return -drain
    if sleep + EPS >= onset:
        return 0.0
    return SLEEP_RECOVER


def _sleep_formula(channels, asleep):
    if not asleep:
        return F_SLEEP_WAKE
    if not channels:
        return F_SLEEP_RECOVER
    if any(channel["stimulus"] in deep_kinds() for channel in channels):
        return F_SLEEP_DEEP
    return F_SLEEP_TOUCH


def _require_channels(channels, sensitivity, fact_id):
    for channel in channels:
        name = channel["channel"]
        if name not in sensitivity:
            raise EngineError(
                "invalid_fact",
                "stimulus %s channel %s is not in the sensitivity table" % (fact_id, name),
            )


def _check_claims(claims, events, by_subject, finals, phenomena=()):
    rows = []
    for claim in claims:
        subject = claim["subject"]
        kind = claim["kind"]
        if kind == "phenomena_ack":
            hit = any(
                item["subject"] == subject
                and item["fact_id"] == claim["fact_id"]
                for item in phenomena
            )
            rows.append(
                _claim_row(
                    claim,
                    passed=hit,
                    detail=(
                        "phenomenon computed for %s" % claim["fact_id"]
                        if hit
                        else "no phenomenon computed for %s"
                        % claim["fact_id"]
                    ),
                    computed=None,
                )
            )
            continue
        through = claim.get("through_min")
        end_min = (finals.get(subject) or {}).get("end_min")
        if through is None:
            through = end_min
        peaks = [
            ev
            for ev in events
            if ev["subject"] == subject and ev["kind"] == "peak"
        ]
        wakes = [
            ev for ev in events if ev["subject"] == subject and ev["kind"] == "wake"
        ]
        if kind == "no_peak":
            hit = _first_at_or_before(peaks, through)
            rows.append(
                _claim_row(
                    claim,
                    passed=hit is None,
                    detail=_miss("peak", hit, through, "none"),
                    computed=None if hit is None else hit["at_min"],
                )
            )
            continue
        if kind == "no_wake":
            hit = _first_at_or_before(wakes, through)
            rows.append(
                _claim_row(
                    claim,
                    passed=hit is None,
                    detail=_miss("wake", hit, through, "none"),
                    computed=None if hit is None else hit["at_min"],
                )
            )
            continue
        if kind == "asleep_throughout":
            facts = by_subject.get(subject) or []
            started = bool(facts[0]["asleep"]) if facts else False
            hit = _first_at_or_before(wakes, through)
            passed = started and hit is None
            detail = "subject was not asleep at start"
            if not started:
                detail = "subject was not asleep at start"
            elif hit is not None:
                detail = _miss("wake", hit, through, "none")
            else:
                detail = "asleep through %s" % through
            rows.append(
                _claim_row(
                    claim,
                    passed=passed,
                    detail=detail,
                    computed=None if hit is None else hit["at_min"],
                )
            )
            continue
        if kind == "peak_at":
            hit = _match_at(peaks, claim["at_min"])
            computed = peaks[0]["at_min"] if peaks else None
            rows.append(
                _claim_row(
                    claim,
                    passed=hit is not None,
                    detail=_at_detail("peak", claim["at_min"], computed),
                    computed=computed,
                )
            )
            continue
        if kind == "wake_at":
            hit = _match_at(wakes, claim["at_min"])
            computed = wakes[0]["at_min"] if wakes else None
            rows.append(
                _claim_row(
                    claim,
                    passed=hit is not None,
                    detail=_at_detail("wake", claim["at_min"], computed),
                    computed=computed,
                )
            )
            continue
    return rows


def _first_at_or_before(events, through):
    if through is None:
        return events[0] if events else None
    for ev in events:
        if ev["at_min"] <= through + AT_TOL:
            return ev
    return None


def _match_at(events, at_min):
    for ev in events:
        if abs(ev["at_min"] - float(at_min)) <= AT_TOL:
            return ev
    return None


def _claim_row(claim, passed, detail, computed):
    row = {
        "id": claim["id"],
        "claim_id": claim["id"],
        "kind": claim["kind"],
        "subject": claim["subject"],
        "passed": bool(passed),
        "detail": detail,
    }
    if computed is not None:
        row["computed_at_min"] = computed
    if "through_min" in claim:
        row["through_min"] = claim["through_min"]
    if "at_min" in claim:
        row["at_min"] = claim["at_min"]
    if "fact_id" in claim:
        row["fact_id"] = claim["fact_id"]
    return row


def _miss(name, hit, through, expected):
    if hit is None:
        return "%s: %s (through %s)" % (name, expected, through)
    return "%s at %s (claim through %s)" % (name, hit["at_min"], through)


def _at_detail(name, claimed, computed):
    if computed is None:
        return "no %s (claimed %s)" % (name, claimed)
    return "%s at %s (claimed %s)" % (name, computed, claimed)


def _derived_peak(fact, subject, subject_form, seen_ids):
    fid = _unique_id("v3-%s-peak" % fact["id"], seen_ids)
    participants = list(fact.get("participants") or [subject])
    return {
        "id": fid,
        "type": "peak",
        "subject": subject,
        "subject_form": subject_form,
        "participants": participants,
    }


def _derived_interrupt(fact, subject, seen_ids):
    fid = _unique_id("v3-%s-interrupt" % fact["id"], seen_ids)
    return {
        "id": fid,
        "type": "pleasure_interrupted",
        "subject": subject,
    }


def _unique_id(base, seen_ids):
    if base not in seen_ids:
        return base
    n = 2
    while True:
        candidate = "%s-%s" % (base, n)
        if candidate not in seen_ids:
            return candidate
        n += 1


def _event(kind, subject, at_min, fact_id, asleep, pleasure=None, sleep=None, woke=False):
    row = {
        "kind": kind,
        "subject": subject,
        "at_min": float(at_min),
        "fact_id": fact_id,
        "asleep": bool(asleep),
    }
    if pleasure is not None:
        row["pleasure"] = float(pleasure)
    if sleep is not None:
        row["sleep"] = float(sleep)
    if woke:
        row["woke"] = True
    return row


def _book_end(subject, fact_id, pleasure, sleep, booked_p, booked_s, formula_p, formula_s):
    return _book_values(
        subject, fact_id, pleasure, sleep, booked_p, booked_s, formula_p, formula_s
    )


def _book_values(
    subject, fact_id, pleasure, sleep, booked_p, booked_s, formula_p, formula_s
):
    records = []
    new_p = _round_param(pleasure)
    new_s = _round_param(sleep)
    if new_p != booked_p:
        records.append(
            _record(subject, "pleasure", new_p - booked_p, formula_p, fact_id)
        )
        booked_p = new_p
    if new_s != booked_s:
        records.append(
            _record(subject, "sleepiness", new_s - booked_s, formula_s, fact_id)
        )
        booked_s = new_s
    return booked_p, booked_s, records


def _record(subject, parameter, delta, formula, fact_id):
    return {
        "character_id": subject,
        "parameter": parameter,
        "delta": int(delta),
        "formula": formula,
        "stimulus_id": fact_id,
    }


def _dedupe_records(records):
    """Keep the last booked value per (subject, parameter) at each fact.

    Intermediate split books for the same fact collapse so the ledger
    still replays to the value at the last crossing or span end.
    """
    # Keep chronological rows but drop a row whose net with the previous
    # same-key row is superseded before a different fact_id. Simpler:
    # keep all non-zero rows in order; callers already skip zeros.
    out = []
    for row in records:
        if not row["delta"]:
            continue
        out.append(row)
    return out


def _sensitivity(character):
    defaults = config_mod.current().get("sensitivity") or {}
    merged = dict(defaults) if isinstance(defaults, dict) else {}
    params = character.get("params") if isinstance(character, dict) else None
    if isinstance(params, dict) and isinstance(params.get("sensitivity"), dict):
        merged.update(params["sensitivity"])
    return merged


def _shame_factor(current, legacy=False):
    """Pleasure-gain shame correction: 1 + shame * 0.02.

    shame is read from the subject's current params — the same map
    that seeds pleasure/sleepiness in _compute_subject. A record without
    shame (old format) gets factor 1: no correction, no error.
    The decay branch never carries the correction.
    """
    if not isinstance(current, dict):
        return 1.0
    value = current.get("shame")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 1.0
    per = SHAME_GAIN_PER_POINT_LEGACY if legacy else SHAME_GAIN_PER_POINT
    return 1.0 + float(value) * per


def _tension_factor(fact):
    from engine.channels import tension_sensitivity_factor
    return tension_sensitivity_factor((fact or {}).get("scene_tension"))


def _alert_factor(current):
    """Pleasure-gain alertness correction: 1 + alertness * 0.02.

    alertness is the subject's stock value in the same current map the
    shame correction reads (user ruling 2026-11-30: the higher the protagonist
    alertness, the more sensitive the protagonist is). A record without alertness
    gets factor 1. The decay branch never carries the correction.
    """
    if not isinstance(current, dict):
        return 1.0
    value = current.get("alertness")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 1.0
    return 1.0 + float(value) * ALERT_GAIN_PER_POINT_LEGACY


def _gain_factor(current, legacy=False):
    """Standing gain multipliers from the subject's current params.

    The libido / fatigue band factors reuse willingness._libido_parts /
    _fatigue_parts verbatim — the same numbers the willingness
    rollup publishes as pleasure_rate_factor (libido 60-79 x1.2,
    80-100 x1.5; fatigue 40-59 x0.9, 60-79 x0.8; otherwise x1) -
    times the alertness correction. All three read the segment-start
    current map, the same data surface as the shame correction, so
    the combined factor is constant across a segment's spans. A
    missing value is neutral for its term (band factor 1 via a 0
    reading, alertness factor 1).
    """
    if not isinstance(current, dict):
        return 1.0

    def _band_value(name):
        value = current.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return 0
        return int(value)

    libido_factor = float(_libido_parts(_band_value("libido"))[0])
    fatigue_factor = float(_fatigue_parts(_band_value("fatigue"))[0])
    factor = libido_factor * fatigue_factor
    if legacy:  # pre-v2.1 alertness correction
        factor *= _alert_factor(current)
    return factor  # v2.1: alertness sealed; no longer enters the gain


def _pleasure_band(peak):
    """Band index of a pleasure peak: 1-29 / 30-59 / 60-79 / 80-99.

    Below 1 there is nothing to show; 100 is the peak chain's,
    never a phenomenon band.
    """
    if peak < 1.0 - EPS:
        return None
    if peak < 30.0:
        return 0
    if peak < 60.0:
        return 1
    if peak < 80.0:
        return 2
    if peak < 100.0:
        return 3
    return None


def sleep_phenomenon(peak, sleep_depth, libido):
    """The reflex family one asleep span showed, or None.

    `peak` is the span's highest pleasure, `sleep_depth` the sleepiness
    at that peak, `libido` the subject's stock libido. The clinging
    family appears from band 1 up; deep sleep (sleepiness >= 60)
    pushes that threshold one band up, stock libido 80-100 pulls it
    one band down (60-79 does not correct).
    """
    band = _pleasure_band(peak)
    if band is None:
        return None
    cutoff = 1
    if sleep_depth >= PHENOMENA_DEEP_SLEEP:
        cutoff += 1
    if libido >= PHENOMENA_LIBIDO_ADVANCE:
        cutoff -= 1
    phenomena = config_mod.current().get("phenomena") or {}
    if band >= cutoff:
        return {"family": "clinging", "items": list(phenomena.get("clinging") or [])}
    return {"family": "guarding", "items": list(phenomena.get("guarding") or [])}


def _fact_sleep_phenomenon(fact_id, subject, spans, events, libido):
    """One stimulus fact's phenomenon record, or None.

    Only the fact's asleep sub-spans count. A fact whose asleep
    portion reached a peak belongs to the peak chain (a sleep
    peak also wakes), never to the phenomenon table.
    """
    asleep_spans = [span for span in spans if span["asleep"]]
    if not asleep_spans:
        return None
    if any(
        ev["kind"] == "peak" and ev.get("asleep") for ev in events
    ):
        return None
    peak = 0.0
    depth = None
    for span in asleep_spans:
        top = max(span["pleasure_start"], span["pleasure_end"])
        if top > peak:
            peak = top
            depth = (
                span["sleep_end"]
                if span["pleasure_end"] >= span["pleasure_start"]
                else span["sleep_start"]
            )
    if depth is None:
        depth = asleep_spans[-1]["sleep_end"]
    found = sleep_phenomenon(peak, depth, libido)
    if found is None:
        return None
    return {
        "fact_id": fact_id,
        "subject": subject,
        "family": found["family"],
        "items": found["items"],
        "peak": round(peak, 4),
    }


def check_phenomena_acks(claims, phenomena):
    """Reconcile phenomena_ack claims with computed phenomena.

    Mirrors the peak gate: every computed phenomenon must be
    acknowledged by a claim naming its (subject, fact_id) —
    `phenomena_unacknowledged` — and an acknowledgement naming no
    computed phenomenon is `phenomena_mismatch`. Prose never counts.
    """
    acked = {
        (str(claim.get("subject")), str(claim.get("fact_id")))
        for claim in claims or []
        if claim.get("kind") == "phenomena_ack"
    }
    produced = {
        (str(item.get("subject")), str(item.get("fact_id")))
        for item in phenomena or []
    }
    for subject, fact_id in sorted(produced):
        if (subject, fact_id) not in acked:
            raise EngineError(
                "phenomena_unacknowledged",
                "computed sleep phenomenon for %s in stimulus %s has "
                "no phenomena_ack claim" % (subject, fact_id),
            )
    for subject, fact_id in sorted(acked):
        if (subject, fact_id) not in produced:
            raise EngineError(
                "phenomena_mismatch",
                "phenomena_ack for %s in stimulus %s matches no "
                "computed phenomenon" % (subject, fact_id),
            )


def fact_grain_map(facts, grain_windows):
    """{fact_id: grain} from filing order and declared offsets.

    A fact's grain is the window holding its start minute; facts
    without `offset_min` start where the previous fact ended, the
    same cursor walk the calculator itself performs.
    """
    out = {}
    if not grain_windows:
        return out
    cursor = 0.0
    for fact in facts or []:
        if not isinstance(fact, dict) or fact.get("type") != "stimulus":
            continue
        if "offset_min" in fact:
            start = float(fact["offset_min"])
        else:
            start = cursor
        out[str(fact["id"])] = _grain_at_offset(grain_windows, start)
        cursor = start + float(fact.get("duration_min") or 0)
    return out


def check_shame_perception(shame_events, facts, spans, grain_windows):
    """Reject perceived=true shame claims for fully-asleep grains.

    The perception gate (user ruling 2026-12-02): a beat's shame
    books only when the subject perceived the acts at the time. The
    declaration's `perceived` flag is cross-checked against the
    computed spans — when every contact span of the subject in the
    event's grain is asleep, a perceived=true declaration is a
    misreport and the filing is refused (`shame_event_unperceived`).
    A grain with no contact spans carries no evidence either way
    and is left to the declaration.
    """
    declared = [
        event
        for event in shame_events or []
        if event.get("perceived", True)
    ]
    if not declared or not grain_windows:
        return
    grain_of = fact_grain_map(facts, grain_windows)
    contact = {}
    for span in spans or []:
        if not (span["pleasure_rate"] > EPS or span["sleep_rate"] < -EPS):
            continue
        grain = grain_of.get(str(span["fact_id"]))
        if grain is None:
            continue
        key = (str(span["subject"]), grain)
        contact.setdefault(key, []).append(bool(span["asleep"]))
    for event in declared:
        flags = contact.get((str(event["subject"]), event["grain"]))
        if flags and all(flags):
            raise EngineError(
                "shame_event_unperceived",
                "shame event %s declares perceived=true for %s grain "
                "%s, but every stimulus span in that grain is asleep"
                % (event["id"], event["subject"], event["grain"]),
            )


def validate_shame_events(events, character_ids, participants=None):
    """Shape-check per-beat shame declarations from a stimulus filing.

    A declaration carries variables only — the beat's acts, the scene,
    and the actor of the beat's highest act; every delta is computed
    by `shame_trajectory`, never declared. At most one event per
    (subject, grain): a beat pools all of its acts into one event.
    Returns the events as plain dicts in filing order.
    """
    if events is None:
        return []
    rows = require_list(events, "shame_events", code="invalid_fact")
    known = {str(cid) for cid in character_ids or ()}
    people = None
    if participants is not None:
        people = {str(pid) for pid in participants}
    out = []
    seen_ids = set()
    seen_keys = set()
    for i, event in enumerate(rows):
        what = "shame_events[%s]" % i
        require_object(event, what, code="invalid_fact")
        for key in event:
            if key not in SHAME_EVENT_KEYS + SHAME_EVENT_OPTIONAL_KEYS:
                raise EngineError(
                    "invalid_fact", "%s has unknown key %s" % (what, key)
                )
        for key in SHAME_EVENT_KEYS:
            if key not in event:
                raise EngineError(
                    "invalid_fact", "%s is missing %s" % (what, key)
                )
        if "coordinate" in event:
            coord = event["coordinate"]
            if (
                not isinstance(coord, dict)
                or coord.get("a") not in ("A1", "A2", "A3")
                or not isinstance(coord.get("b"), int)
                or not isinstance(coord.get("c"), int)
            ):
                raise EngineError(
                    "invalid_fact",
                    "%s.coordinate must be {a: A1/A2/A3, b: int, c: int}" % what,
                )
        if "s_rung" in event:
            raw_rung = event["s_rung"]
            if isinstance(raw_rung, dict):
                raw_rung = raw_rung.get("rung")
            if not (
                isinstance(raw_rung, str)
                and raw_rung[:1].upper() == "S"
                and raw_rung[1:].isdigit()
                and 1 <= int(raw_rung[1:]) <= 16
            ):
                raise EngineError(
                    "invalid_fact",
                    "%s.s_rung must be an S1-S16 rung" % what,
                )
        if "perceived" in event and type(event["perceived"]) is not bool:
            raise EngineError(
                "invalid_fact", "%s.perceived must be a boolean" % what
            )
        event_id = nonempty_text(event["id"], "%s.id" % what, code="invalid_fact")
        if event_id in seen_ids:
            raise EngineError(
                "invalid_fact", "shame event id %s is used twice" % event_id
            )
        seen_ids.add(event_id)
        subject = nonempty_text(
            event["subject"], "%s.subject" % what, code="invalid_fact"
        )
        actor = nonempty_text(
            event["actor"], "%s.actor" % what, code="invalid_fact"
        )
        for label, cid in (("subject", subject), ("actor", actor)):
            if cid not in known:
                raise EngineError(
                    "invalid_fact",
                    "%s.%s %s is not a known character" % (what, label, cid),
                )
            if people is not None and cid not in people:
                raise EngineError(
                    "invalid_fact",
                    "%s.%s %s is not a segment participant" % (what, label, cid),
                )
        if actor == subject:
            raise EngineError(
                "invalid_fact", "%s actor is the subject" % what
            )
        grain = event["grain"]
        if type(grain) is not int or grain < 1 or grain > 5:
            raise EngineError(
                "invalid_fact", "%s.grain must be an integer 1..5" % what
            )
        key = (subject, grain)
        if key in seen_keys:
            raise EngineError(
                "invalid_fact",
                "shame events for %s grain %s are declared twice" % key,
            )
        seen_keys.add(key)
        acts = require_list(event["acts"], "%s.acts" % what, code="invalid_fact")
        if not acts:
            raise EngineError(
                "invalid_fact", "%s.acts must name at least one act" % what
            )
        seen_acts = set()
        for act in acts:
            if not isinstance(act, str) or act not in shame_act_values():
                raise EngineError(
                    "invalid_fact",
                    "%s.acts names an unknown act %r" % (what, act),
                )
            if act in seen_acts:
                raise EngineError(
                    "invalid_fact", "%s.acts repeats %s" % (what, act)
                )
            seen_acts.add(act)
        scene = event["scene"]
        if scene not in shame_scene_factors():
            raise EngineError(
                "invalid_fact", "%s.scene is not a shame scene" % what
            )
        row = {
            "id": event_id,
            "subject": subject,
            "actor": actor,
            "grain": grain,
            "acts": list(acts),
            "scene": scene,
            "perceived": bool(event.get("perceived", True)),
        }
        # v1.87/v1.89 derivation citations ride along so the caller
        # can reconcile acts against the coordinate / S rung tags.
        if "coordinate" in event:
            row["coordinate"] = dict(event["coordinate"])
        if "s_rung" in event:
            raw_rung = event["s_rung"]
            if isinstance(raw_rung, dict):
                raw_rung = raw_rung.get("rung")
            row["s_rung"] = "S%s" % int(str(raw_rung)[1:])
        out.append(row)
    return out


def shame_beat_delta(acts, scene, insider):
    """One beat's shame increment, rounded half-up to an integer.

    Top three act values weighted 1 / 0.5 / 0.3, times the scene
    factor, times the insider discount when it applies.
    """
    values = sorted((shame_act_values()[act] for act in acts), reverse=True)[:3]
    total = 0.0
    for value, weight in zip(values, SHAME_BEAT_WEIGHTS):
        total += value * weight
    total *= shame_scene_factors()[scene]
    if insider:
        total *= SHAME_INSIDER_DISCOUNT
    return int(math.floor(total + 0.5))


def shame_insider(pairs_state, subject, actor, legacy=False):
    """v2.1: insider = insiders.json registry only (intimacy sealed).

    `pairs_state` may carry {"insiders": [...]} injected by the
    caller from the registry. Legacy (pre-v2.1 segment) recompute
    uses the generation-time criterion: directed intimacy >= 50.
    """
    if not isinstance(pairs_state, dict):
        return False
    if legacy:
        current = pairs_state.get("current")
        if not isinstance(current, dict):
            return False
        targets = current.get(str(subject))
        if not isinstance(targets, dict):
            return False
        cell = targets.get(str(actor))
        if not isinstance(cell, dict):
            return False
        value = cell.get("intimacy")
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and value >= SHAME_INSIDER_MIN_INTIMACY
        )
    insiders = pairs_state.get("insiders")
    if isinstance(insiders, (list, tuple, set)):
        return str(actor) in {str(i) for i in insiders}
    return False


def _shame_formula(delta, grain, acts, scene, insider):
    ranked = sorted(acts, key=lambda act: (-shame_act_values()[act], act))[:3]
    parts = "＋".join(
        "%s%d×%s" % (act, shame_act_values()[act], "%g" % weight)
        for act, weight in zip(ranked, SHAME_BEAT_WEIGHTS)
    )
    return F_SHAME_BEAT.format(
        delta="%+d" % delta,
        grain=grain,
        parts=parts,
        scene=scene,
        scene_factor="%.1f" % shame_scene_factors()[scene],
        insider_part=", insider x0.5" if insider else "",
    )


def shame_trajectory(shame_events, start_values, pairs_state, legacy=False):
    """Per-subject shame trajectory over a segment's beats.

    `start_values` maps subject → shame at the segment start.
    Returns (trajectory, records): trajectory[subject] is
    {"start": v, "beats": [{"grain", "delta", "after"}], "current": v}
    with unclamped running values (the 0..100 clamp applies when the
    rows are booked at close, exactly as for pleasure); records are
    params rows in the `_record` shape, one per declared beat.
    """
    by_subject = {}
    for event in shame_events or []:
        # Perception gate: an event the subject did not perceive at
        # the time is skipped entirely — no trajectory step, no
        # record, and its acts occupy no slot in any top-three.
        if event.get("perceived") is False:
            continue
        by_subject.setdefault(str(event["subject"]), []).append(event)
    trajectory = {}
    records = []
    for subject, rows in by_subject.items():
        value = int((start_values or {}).get(subject) or 0)
        start = value
        beats = []
        for event in sorted(rows, key=lambda item: item["grain"]):
            insider = shame_insider(pairs_state, subject, str(event["actor"]), legacy=legacy)
            delta = shame_beat_delta(event["acts"], event["scene"], insider)
            value += delta
            beats.append(
                {"grain": event["grain"], "delta": delta, "after": value}
            )
            records.append(
                _record(
                    subject,
                    "shame",
                    delta,
                    _shame_formula(
                        delta, event["grain"], event["acts"], event["scene"], insider
                    ),
                    str(event["id"]),
                )
            )
        trajectory[subject] = {"start": start, "beats": beats, "current": value}
    return trajectory, records


def shame_value_at(trajectory_row, grain):
    """The shame carried at the START of `grain` in a trajectory row."""
    if not trajectory_row:
        return None
    value = trajectory_row["start"]
    for beat in trajectory_row["beats"]:
        if beat["grain"] < grain:
            value = beat["after"]
        else:
            break
    return value


def shame_at_grain_map(shame_events, start_values, pairs_state, grains=(1, 2, 3, 4, 5), legacy=False):
    """{subject: {grain: shame at that grain's start}} for beat records."""
    trajectory, _records = shame_trajectory(
        shame_events, start_values, pairs_state, legacy=legacy)
    out = {}
    for subject, row in trajectory.items():
        out[subject] = {str(grain): shame_value_at(row, grain) for grain in grains}
    return out


def _grain_at_offset(grain_windows, offset):
    """The grain whose [start, end) window holds `offset` minutes.

    An offset before the first window reads as the first grain, one
    past the last window as the last grain.
    """
    if not grain_windows:
        return None
    chosen = grain_windows[0][0]
    for index, start, end in grain_windows:
        if offset < start:
            break
        chosen = index
        if offset < end:
            return index
    return chosen


def _current_map(state_file):
    if isinstance(state_file, dict) and isinstance(state_file.get("current"), dict):
        return state_file["current"]
    return {}


def _clamp(value):
    if value < PARAM_MIN:
        return float(PARAM_MIN)
    if value > PARAM_MAX:
        return float(PARAM_MAX)
    return float(value)


def _round_param(value):
    if value >= 0:
        return int(value + 0.5)
    return -int(-value + 0.5)


def _require_number(value, what, code, minimum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EngineError(code, "%s must be a number" % what)
    if minimum is not None and value < minimum:
        raise EngineError(code, "%s must be >= %s" % (what, minimum))
    return float(value)
