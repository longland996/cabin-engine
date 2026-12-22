"""Open-segment and close-segment parameter settlement.

Current values move only by ledger rows this module appends. Operators
hand the engine structured facts. They do not hand it deltas. Rates are
constant on one settled span. Per-minute pleasure and sleep-stimulus
ticks are not implemented. Anomaly registration is consumed here: the
tag enum, alertness +15, and the suspicion clause named by the entry.
No salience score is computed.
"""

from __future__ import annotations

import copy
import math

from engine import config as config_mod
from engine.compute import STIMULUS_FACT_KEYS, subject_forms, validate_stimulus_channels
from engine.errors import EngineError
from engine.params import PAIR_PARAMS, PARAM_MAX, PARAM_MIN, PERSONAL_PARAMS
from engine.schema import (
    lookup_present,
    nonempty_text,
    parse_iso8601,
    require_list,
    require_object,
)


# Activity of a segment. Prose `activity` is not read.
ACTIVITY_KINDS = ("office", "leisure_scene", "exercise", "housework", "intimate", "sleep")

FACT_TYPES = (
    "peak",
    "close_no_peak",
    "tease_or_touch",
    "pleasure_interrupted",
    "exposure",
    "anomaly",
    "anomaly_conclusive",
    "submission",
    "resistance_success",
    "sanction_reward",
    "sanction_punishment",
    "daily_negative",
    "coerced_touch",
    "coerced_deep",
    "coerced_complete",
    "coerced_supplement",
    "suppression_endured",
    "axis_s_endured",
    "stance",
    "shared_positive",
    "physical_intimacy",
    "care_or_confide",
    "betrayal_or_conflict",
    "indirect_clue",
    "direct_witness",
    "credible_explanation",
    "threat",
    "threat_resolved",
    "stimulus",
    "anomaly_registration",
)

# Fixed anomaly vocabulary. statement_contradiction is the only conclusive tag. The engine
# stamps `conclusive` from this set. It does not score how noticeable
# a tag is, and it does not accept a tag outside the list.
ANOMALY_TAGS = (
    "sound_anomaly",
    "light_anomaly",
    "clothing_anomaly",
    "object_moved",
    "scent_anomaly",
    "time_anomaly",
    "body_trace",
    "digital_trace",
    "other_anomaly",
    "statement_contradiction",
)
CONCLUSIVE_ANOMALY_TAGS = frozenset(("statement_contradiction",))
ANOMALY_CLASSES = ("indirect", "direct")
ANOMALY_REGISTRATION_KEYS = (
    "witness",
    "tag",
    "fact_ref",
    "classification",
    "to",
)

INTIMATE_EXPERIENCE_TYPES = ("peak", "close_no_peak", "tease_or_touch", "stimulus")
ESCALATED_FACT_TYPES = INTIMATE_EXPERIENCE_TYPES + ("pleasure_interrupted", "exposure")
PERSONAL_FACT_TYPES = (
    "peak",
    "close_no_peak",
    "tease_or_touch",
    "pleasure_interrupted",
    "exposure",
    "anomaly",
    "anomaly_conclusive",
    "threat",
    "stimulus",
)
PAIR_FACT_TYPES = (
    "submission",
    "resistance_success",
    "sanction_reward",
    "sanction_punishment",
    "daily_negative",
    "coerced_touch",
    "coerced_deep",
    "coerced_complete",
    "coerced_supplement",
    "suppression_endured",
    "axis_s_endured",
    "shared_positive",
    "physical_intimacy",
    "care_or_confide",
    "betrayal_or_conflict",
    "indirect_clue",
    "direct_witness",
    "credible_explanation",
)

SEVERITY_BASE = {"severe": 60, "moderate": 40, "minor": 20}


def exposure_sites():
    """Pack-configured exposure sites: {site: {rank, delta, act, formula?}}."""
    sites = config_mod.current().get("exposure_sites") or {}
    return sites if isinstance(sites, dict) else {}


def peak_booking(form):
    """Extra peak booking for one opaque subject form, or None."""
    booking = config_mod.current().get("peak_booking") or {}
    row = booking.get(str(form)) if isinstance(booking, dict) else None
    return row if isinstance(row, dict) else None


HOUR = 3600
DAY = 86400

# Contractual clause names. Ledger rows use these strings unchanged.
F_FATIGUE_LIGHT = "fatigue +2/h: office, leisure"
F_FATIGUE_MED = "fatigue +5/h: exercise, housework"
F_FATIGUE_INTIMATE = "fatigue +10/h: intimate"
F_FATIGUE_INTIMATE_MID = "fatigue +7/h: intimate (libido 60-79)"
F_FATIGUE_INTIMATE_HIGH = "fatigue +5/h: intimate (libido 80-100)"
F_FATIGUE_SLEEP_DEEP = "fatigue -10/h: deep sleep (sleepiness>=60)"
F_FATIGUE_SLEEP_MID = "fatigue -7/h: ordinary sleep (sleepiness 40-59)"
F_FATIGUE_SLEEP_LIGHT = "fatigue -5/h: light sleep (sleepiness<40)"
F_LIBIDO_HIGH = "libido mixed-curve accumulation (high type T=24h, seam 50, cap 100)"
F_LIBIDO_NORMAL = "libido mixed-curve accumulation (normal type T=36h, seam 50, cap 100)"
F_ACTOR_COMPLETION = "libido -20: one completion"
F_ACTOR_INTIMATE_NO_COMPLETE = "libido +15: intimate without completion"
F_CYCLE = "libido +10: inside cycle window"
F_CYCLE_REVOKE = "libido -10: cycle window ended, revoked"
SEALED_ALERT_DECAY = "alertness -5/h: anomaly +15 decays to baseline"
SEALED_NEGLECT = "intimacy -1/day: neglect drift"
F_SLEEP_ONSET = "sleepiness: onset value = baseline + fatigue x 0.3"
F_PLEASURE_DECAY_DRIFT = "pleasure -5/min: inter-segment drift decay to 0"
F_PEAK = "libido -20: own peak"
F_INTIMATE_NO_PEAK = "libido +15: intimate without peak"
F_TEASE = "libido +5: teased or touched without release"
F_PLEASURE_CUT = "libido +10: pleasure>=80 interrupted before peak"
F_SHAME_SURFACE = "shame +5: outsider-witnessed exposure"
F_SHAME_INTERNAL = "shame +10: outsider-witnessed close exposure"
F_SHAME_DOUBLE = "shame x2: multiple outsider witnesses"
F_SHAME_ZERO = "shame +0: witnesses all insiders or none"
F_SHAME_DECAY = "shame -10/h: decays to baseline outside escalated activity"
F_ACTOR_PEAK = "fatigue +10: actor peak"
F_OBEY_SUBMIT_MAJOR = "obedience +5: submitted to counterpart (major)"
F_OBEY_SUBMIT_DAILY = "obedience +1: submitted to counterpart (daily)"
F_OBEY_RESIST = "obedience -5: resisted but counterpart prevailed"
F_OBEY_REWARD = "obedience +3: reward/punishment honored"
F_OBEY_PUNISH = "obedience -3: reward/punishment honored"
F_OBEY_DAILY_MINUS = "obedience -1: daily friction (talked back)"
F_OBEY_COERCED_TOUCH = "obedience +1: coerced touch landed"
F_OBEY_COERCED_DEEP = "obedience +3: coerced deep contact landed"
F_OBEY_COERCED_COMPLETION = "obedience +5: coerced completion landed"
F_OBEY_COERCED_SUPPLEMENT_2 = "obedience +2: coerced landing topped up to event highest tier (user_task)"
F_OBEY_COERCED_SUPPLEMENT_4 = "obedience +4: coerced landing topped up to event highest tier (user_task)"
F_OBEY_SUPPRESSION_ENDURED = "obedience +3: endured suppression (suppression line)"
F_OBEY_AXIS_S_ENDURED = "obedience +3: endured axis-S landing"
SEALED_BOND_SHARED = "intimacy +3: shared positive experience"
SEALED_BOND_BODY = "intimacy +5: physical closeness"
SEALED_BOND_CARE = "intimacy +3: care or confiding"
SEALED_BOND_BREAK = "intimacy -8: betrayal or major conflict"
F_SUS_INDIRECT = "suspicion +5: one indirect clue set registered"
F_SUS_DIRECT = "suspicion +15: one directly witnessed fact set"
F_SUS_CLEAR = "suspicion -10: dissolved by credible explanation"
SEALED_ALERT_ANOMALY = "alertness +15: anomaly event"
SEALED_ALERT_SOLID = "alertness +15: conclusive evidence"
SEALED_TENSION = "tension = severity (severe 60 / moderate 40 / minor 20) + 5 per tenth past deadline"

PAIR_CLAUSES = {
    "resistance_success": ("obedience", -5, F_OBEY_RESIST),
    "sanction_reward": ("obedience", 3, F_OBEY_REWARD),
    "sanction_punishment": ("obedience", -3, F_OBEY_PUNISH),
    "daily_negative": ("obedience", -1, F_OBEY_DAILY_MINUS),
    "coerced_touch": ("obedience", 1, F_OBEY_COERCED_TOUCH),
    "coerced_deep": ("obedience", 3, F_OBEY_COERCED_DEEP),
    "coerced_complete": ("obedience", 5, F_OBEY_COERCED_COMPLETION),
    "suppression_endured": ("obedience", 3, F_OBEY_SUPPRESSION_ENDURED),
    "axis_s_endured": ("obedience", 3, F_OBEY_AXIS_S_ENDURED),
    "shared_positive": ("intimacy", 3, SEALED_BOND_SHARED),
    "physical_intimacy": ("intimacy", 5, SEALED_BOND_BODY),
    "care_or_confide": ("intimacy", 3, SEALED_BOND_CARE),
    "betrayal_or_conflict": ("intimacy", -8, SEALED_BOND_BREAK),
    "indirect_clue": ("suspicion", 5, F_SUS_INDIRECT),
    "direct_witness": ("suspicion", 15, F_SUS_DIRECT),
    "credible_explanation": ("suspicion", -10, F_SUS_CLEAR),
}

# Submission is graded, so its clause cannot live in PAIR_CLAUSES.
SUBMISSION_CLAUSES = {
    "major_submission": (5, F_OBEY_SUBMIT_MAJOR),
    "daily_submission": (1, F_OBEY_SUBMIT_DAILY),
}
# v1.91 user_task cross-segment supplement: the engine converts a
# filed coerced tier into the increment still owed toward the event
# highest tier (+1 -> +2 -> +2; touch straight to completion +4).
# grade carries the increment; executors never file this type.
COERCED_SUPPLEMENT_CLAUSES = {
    2: (2, F_OBEY_COERCED_SUPPLEMENT_2),
    4: (4, F_OBEY_COERCED_SUPPLEMENT_4),
}
COERCED_TIER_VALUES = {
    "coerced_touch": 1,
    "coerced_deep": 3,
    "coerced_complete": 5,
}
STANCE_VALUES = ("endorsed_voluntary", "voluntary_unendorsed", "coerced_execution", "uninvolved")
INTIMACY_FACT_TYPES = ("shared_positive", "physical_intimacy", "care_or_confide")
COERCED_FACT_TYPES = (
    "coerced_touch",
    "coerced_deep",
    "coerced_complete",
)
CARE_AUTHENTICITY_VALUES = ("genuine", "performed")

FORMULAS = frozenset(
    value
    for name, value in globals().items()
    if name.startswith("F_") and isinstance(value, str)
)

SETTLEMENT_REF_PREFIXES = ("facts/", "interval/", "threats/", "cycle/")
FACT_KEYS = (
    "id",
    "type",
    "subject",
    "participants",
    "witnesses",
    "from",
    "to",
    "site",
    "subject_form",
    "severity",
    "deadline",
    "threat_id",
    "stance",
    "grade",
    "authenticity",
)


def normalize_activity_kind(value):
    """Return an activity enum, or None when the field is absent.

    A present value outside the enum is `invalid_activity_kind`. Prose
    `activity` is never passed here.
    """
    if value is None or value == "":
        return None
    if value not in ACTIVITY_KINDS:
        raise EngineError(
            "invalid_activity_kind",
            "activity_kind must be one of: %s" % ", ".join(ACTIVITY_KINDS),
        )
    return value


def settlement_instants(last, start, end, *, first_segment=False):
    """Return (origin, start, end) datetimes when the open span is usable.

    The span is usable when the origin, `start`, and `end` are ISO-8601
    and the segment ends after the origin. The origin is `last`. On the
    first segment of a save that has not settled anything, the origin is
    `start`: that save has not lived the span before the segment, so the
    gap is 0 and only the body can settle. Anything else settles nothing.
    """
    if first_segment and isinstance(start, str) and parse_iso8601(start) is not None:
        last = start
    t_last = parse_iso8601(last) if isinstance(last, str) else None
    t_start = parse_iso8601(start) if isinstance(start, str) else None
    t_end = parse_iso8601(end) if isinstance(end, str) else None
    if t_last is None or t_start is None or t_end is None:
        return None
    if t_end <= t_last:
        return None
    return t_last, t_start, t_end


def body_seconds(start, end):
    """Seconds of a segment's own span, or 0 when the span is not ISO."""
    t_start = parse_iso8601(start) if isinstance(start, str) else None
    t_end = parse_iso8601(end) if isinstance(end, str) else None
    if t_start is None or t_end is None or t_end <= t_start:
        return 0
    return _seconds_between(t_start, t_end)


def validate_facts_document(
    doc, segment_id, known_ids, existing_threat_ids, registration=None,
    pair_constants=None, participants=None
):
    """Shape-check a fact document. Error code: invalid_fact.

    `known_ids` are character ids that have files. Witnesses may name
    someone with no file. A numeric delta is rejected: the executor does
    not write values.

    `registration` is the open-segment context for an anomaly
    registration: present roster, character files, perception-ledger
    sources, and the settlement ref index. A tag outside the vocabulary
    is `anomaly_tag_unknown` and nothing is written. The engine does
    not invent a registration and does not reject one for salience.

    `participants`, when given, is the open segment's roster: the
    record of who took part in the event. A fact casting an acting
    party outside it is `fact_nonparticipant`; the remedy is to
    correct the roster, not the facts. Witnesses are not acting
    parties and are not checked (they may have no file).
    """
    code = "invalid_fact"
    require_object(doc, "facts", code=code)
    if "segment_id" in doc and str(doc.get("segment_id")) != str(segment_id):
        raise EngineError(code, "segment_id does not match the open segment")
    facts = require_list(doc.get("facts"), "facts", code=code)
    known = set(str(item) for item in known_ids)
    threat_ids = set(str(item) for item in existing_threat_ids)
    fact_keys = _registration_fact_keys(registration, segment_id, facts)
    seen = set()
    cleaned = []
    for i, fact in enumerate(facts):
        cleaned.append(
            _validate_one_fact(
                fact,
                i,
                known,
                threat_ids,
                seen,
                code,
                registration=registration,
                fact_keys=fact_keys,
            )
        )
    _validate_variable_gates(cleaned, pair_constants)
    _validate_fact_participants(cleaned, participants)
    return cleaned


def fact_acting_ids(fact):
    """Character ids a fact casts as acting or experiencing parties.

    Subject, pair endpoints and a fact-level participants list
    count. Witnesses do not: they only saw, and may have no
    character file.
    """
    ids = []
    for key in ("subject", "from", "to"):
        if fact.get(key):
            ids.append(str(fact[key]))
    for item in fact.get("participants") or []:
        ids.append(str(item))
    return ids


def _validate_fact_participants(facts, participants):
    """Facts may only cast people who are on the segment's roster.

    The roster is the record of who took part in the event; a
    fact naming someone outside it means the roster is wrong.
    Error code: fact_nonparticipant. No check when the roster
    is not supplied.
    """
    if participants is None:
        return
    roster = set(str(item) for item in participants)
    offenders = []
    for fact in facts:
        for cid in fact_acting_ids(fact):
            if cid not in roster and cid not in offenders:
                offenders.append(cid)
    if offenders:
        raise EngineError(
            "fact_nonparticipant",
            "facts name %s, who are not in the segment participants "
            "%s; correct the participants list so it names everyone "
            "who took part in the event"
            % (", ".join(offenders), ", ".join(sorted(roster))),
        )


def _validate_variable_gates(facts, pair_constants):
    """Cross-fact gates for the settlement variable sheet.

    Stance facts classify each directed pair for this segment. Intimacy
    facts are accepted only for a direction whose stance is endorsed_voluntary.
    Coerced-landing facts (coerced_touch / coerced_deep /
    coerced_complete) are accepted only for a direction whose
    stance is coerced_execution. A pair fact that would move a declared
    constant pair parameter is rejected. A close set that files, for
    the same ordered pair, both a coerced-landing fact and
    resistance_success is rejected: a mixed landing books as coerced
    and the protagonist evasion only discounts degree — resistance_success stands
    only when the protagonist truly prevailed and nothing landed. At most one
    coerced-landing fact per ordered pair (v1.90, user correction
    2026-12-16): the segment books the highest tier reached only
    (touch +1 / deep +3 / complete +5), tiers never stack. Error codes:
    stance_missing, stance_blocks_intimacy, coerced_stance_missing,
    coerced_tier_stacking, resistance_success_conflicts_landing,
    pair_constant, invalid_fact (duplicate stance).
    """
    stances = {}
    for fact in facts:
        if fact["type"] != "stance":
            continue
        key = (str(fact["from"]), str(fact["to"]))
        if key in stances:
            raise EngineError(
                "invalid_fact", "duplicate stance for %s -> %s" % key
            )
        stances[key] = fact["stance"]
    constants = set(pair_constants or ())
    for fact in facts:
        ftype = fact["type"]
        if ftype in INTIMACY_FACT_TYPES:
            key = (str(fact["from"]), str(fact["to"]))
            if key not in stances:
                raise EngineError(
                    "stance_missing",
                    "%s %s -> %s has no stance fact"
                    % (fact["id"], key[0], key[1]),
                )
            if stances[key] != "endorsed_voluntary":
                raise EngineError(
                    "stance_blocks_intimacy",
                    "%s %s -> %s stance is %s"
                    % (fact["id"], key[0], key[1], stances[key]),
                )
        if ftype in COERCED_FACT_TYPES or ftype == "coerced_supplement":
            key = (str(fact["from"]), str(fact["to"]))
            if key not in stances:
                raise EngineError(
                    "coerced_stance_missing",
                    "%s %s -> %s has no stance fact; coerced-landing "
                    "facts require a same-direction stance of coerced_execution"
                    % (fact["id"], key[0], key[1]),
                )
            if stances[key] != "coerced_execution":
                raise EngineError(
                    "coerced_stance_missing",
                    "%s %s -> %s stance is %s, not coerced_execution"
                    % (fact["id"], key[0], key[1], stances[key]),
                )
        if ftype in ("suppression_endured", "axis_s_endured"):
            # v1.84 suppression-line booking: the protagonist enduring a
            # suppression event books obedience +3 toward the
            # suppressor, once per segment per ordered pair. The
            # endurance must be real: the same-direction stance must
            # be coerced_execution (the stance vocabulary's coerced-endurance
            # value). A segment where the protagonist pushed back successfully
            # books nothing — no fact is filed at all.
            key = (str(fact["from"]), str(fact["to"]))
            if key not in stances:
                raise EngineError(
                    "suppression_stance_missing",
                    "%s %s -> %s has no stance fact; %s "
                    "requires a same-direction stance of coerced_execution"
                    % (fact["id"], key[0], key[1], ftype),
                )
            if stances[key] != "coerced_execution":
                raise EngineError(
                    "suppression_stance_missing",
                    "%s %s -> %s stance is %s, not coerced_execution"
                    % (fact["id"], key[0], key[1], stances[key]),
                )
        if constants and ftype in PAIR_FACT_TYPES:
            param = (
                "obedience"
                if ftype in ("submission", "coerced_supplement")
                else PAIR_CLAUSES[ftype][0]
            )
            key = (str(fact["from"]), str(fact["to"]), param)
            if key in constants:
                raise EngineError(
                    "pair_constant",
                    "%s would change constant %s -> %s %s"
                    % (fact["id"], key[0], key[1], param),
                )
    coerced_pairs = set()
    coerced_tiers = {}
    resistance_pairs = set()
    for fact in facts:
        frm = fact.get("from")
        to = fact.get("to")
        if frm is None or to is None:
            continue
        key = (str(frm), str(to))
        if fact["type"] in COERCED_FACT_TYPES or fact["type"] == "coerced_supplement":
            coerced_pairs.add(key)
            coerced_tiers.setdefault(key, []).append(fact["type"])
        elif fact["type"] == "resistance_success":
            resistance_pairs.add(key)
    for key in sorted(coerced_tiers):
        if len(coerced_tiers[key]) > 1:
            raise EngineError(
                "coerced_tier_stacking",
                "%s -> %s files %s in one close set; a segment books "
                "only the highest coerced tier reached (touch +1 / "
                "contact_close +3 / completion +5), tiers never stack"
                % (key[0], key[1], sorted(coerced_tiers[key])),
            )
    for key in sorted(coerced_pairs & resistance_pairs):
        raise EngineError(
            "resistance_success_conflicts_landing",
            "%s -> %s files both a coerced-landing fact and "
            "resistance_success in one close set; a mixed landing "
            "books as coerced, the protagonist evasion only discounts degree"
            % key,
        )


def preview_clauses(facts, prior_facts, compute_shame_subjects=None):
    """Clause names each fact will settle, with no deltas.

    Shame is one row per segment. The winning exposure lists it. Other
    exposures list no shame clause. Threat rows are written at the next
    open, and the preview still names that clause.

    When the segment books shame per beat through the compute channel
    (`compute_shame_subjects` names those subjects), the winning
    exposure of a covered subject lists no legacy clause — the
    per-beat rows are its shame booking.
    """
    shame = select_shame(facts, prior_facts)
    shame_id = shame[0]["id"] if shame else None
    if shame is not None and compute_shame_subjects:
        if str(shame[0]["subject"]) in {str(s) for s in compute_shame_subjects}:
            shame_id = None
    preview = []
    for fact in facts:
        clauses = _nominal_clauses(fact)
        if shame is not None and fact["id"] == shame_id:
            clauses.append(shame[1])
        preview.append(
            {
                "id": fact["id"],
                "type": fact["type"],
                "clauses": clauses,
            }
        )
    return preview


def select_shame(facts, prior_facts):
    """Return (fact, formula, nominal_delta) for the segment's one shame row.

    None when the segment has no exposure. Nominal delta is the table
    amount before the 0..100 clamp and the shame floor.
    """
    # Insider status is anchored BEFORE this segment: only prior facts
    # count. The current segment's own intimate-experience facts never make
    # a first-time counterpart an insider for this settlement.
    insiders = insiders_from(prior_facts)
    best = None
    for index, fact in enumerate(facts):
        if fact["type"] != "exposure":
            continue
        site = fact["site"]
        row = exposure_sites().get(site) or {}
        rank = row.get("rank") or 0
        outsiders = _outsider_witnesses(fact, insiders)
        if best is None or rank > best[0]:
            best = (rank, index, fact, outsiders, row.get("delta") or 0)
    if best is None:
        return None
    _rank, _index, fact, outsiders, base = best
    if not outsiders:
        return fact, F_SHAME_ZERO, 0
    if len(outsiders) >= 2:
        return fact, F_SHAME_DOUBLE, base * 2
    row = exposure_sites().get(fact["site"]) or {}
    formula = row.get("formula") or "shame +%s: outsider-witnessed exposure" % base
    return fact, formula, base


def insiders_from(facts):
    """subject id → set of ids who share an intimate-experience fact with them."""
    insiders = {}
    for fact in facts or []:
        if isinstance(fact, dict) and fact.get("type") in INTIMATE_EXPERIENCE_TYPES:
            _link_insiders(insiders, fact)
    return insiders


def settle_open(
    *,
    segment_id,
    instants,
    end_stamp,
    activity_kind,
    entering_sleep,
    participants,
    characters,
    personal,
    pairs_state,
    threats,
):
    """Book time-drift rows for (last, end]. Return changed states.

    Shame decay and neglect for the segment body are left to close.
    The gap before `start` is decayed and neglected here.
    """
    participants = set(str(pid) for pid in participants)
    threats = copy.deepcopy(threats or [])
    t_last, t_start, t_end = instants
    gap = _seconds_between(t_last, t_start) if t_start > t_last else 0
    if t_start <= t_last:
        body = _seconds_between(t_last, t_end)
    else:
        body = _seconds_between(t_start, t_end) if t_end > t_start else 0
    total = gap + body
    personal_out = {}
    states = _copy_states(personal)
    for cid, state in states.items():
        character = characters.get(cid)
        baselines = _baselines(character)
        if baselines is None or not _is_personal_state(state):
            continue
        before = len(state["ledger"])
        anchor_before = state.get("cycle_anchor")
        _open_character(
            state,
            character,
            baselines,
            segment_id=segment_id,
            timestamp=end_stamp,
            t_last=t_last,
            t_end=t_end,
            total=total,
            gap=gap,
            body=body,
            activity_kind=activity_kind if cid in participants else None,
            entering_sleep=entering_sleep and cid in participants,
        )
        _open_tension(
            state,
            baselines,
            threats,
            cid,
            t_end,
            end_stamp,
        )
        if len(state["ledger"]) != before or state.get("cycle_anchor") != anchor_before:
            personal_out[cid] = state
    pairs_out = None
    if pairs_state is not None and gap > 0:
        pairs_copy = copy.deepcopy(pairs_state)
        before = len(pairs_copy.get("ledger") or [])
        _neglect(pairs_copy, gap, segment_id, end_stamp, interacted=set())
        if len(pairs_copy.get("ledger") or []) != before:
            pairs_out = pairs_copy
    threats_out = None
    if _threats_dirty(threats):
        for item in threats:
            item.pop("_dirty", None)
        threats_out = threats
    return {
        "personal": personal_out,
        "pairs": pairs_out,
        "threats": threats_out,
        "rows": _changed_rows(personal_out, pairs_out),
    }


def settle_close(
    *,
    segment_id,
    start,
    end,
    end_stamp,
    activity_kind,
    participants,
    facts,
    prior_facts,
    characters,
    personal,
    pairs_state,
    threats,
    shame_from_compute=None,
    complete_actors=(),
    intimate_actors=(),
):
    """Book event rows, then shame decay and neglect for the segment body.

    `shame_from_compute` names subjects whose shame this segment
    books per beat through the compute channel: for them the legacy
    one-row exposure booking is skipped (no double booking) and the
    segment body counts as escalated behaviour for shame decay, exactly
    as it already does for exposure subjects. Subjects without a
    per-beat trajectory keep the legacy booking unchanged.
    """
    compute_shame = {str(s) for s in (shame_from_compute or ())}
    facts = list(facts or [])
    participants = set(str(pid) for pid in participants)
    states = _copy_states(personal)
    pairs_copy = copy.deepcopy(pairs_state) if pairs_state is not None else _empty_pairs()
    pairs_before = len(pairs_copy.get("ledger") or [])
    threats = copy.deepcopy(threats or [])
    threats_before = copy.deepcopy(threats)
    stamp = end_stamp if isinstance(end_stamp, str) and end_stamp else "close"
    span = body_seconds(start, end)

    suppression_booked = set()
    for fact in facts:
        if fact.get("type") in ("suppression_endured", "axis_s_endured"):
            # Once per segment per ordered pair (v1.84; v1.89
            # axis_s_endured shares the same cap): repeat filings of the
            # same endurance in one close set book a single +3, and
            # a suppression + axis-S endurance toward the same person in
            # one segment books once, not twice.
            key = (str(fact.get("from")), str(fact.get("to")))
            if key in suppression_booked:
                continue
            suppression_booked.add(key)
        _apply_event(states, pairs_copy, characters, fact, segment_id, stamp)
        _apply_threat_fact(threats, fact, segment_id, stamp)

    # Actor libido jumps: completion -20 once per actor per segment,
    # intimate interaction without completion +15. A peak /
    # close_no_peak fact with the actor as subject already booked the
    # same delta, so skip the actor here.
    peak_subjects = {
        str(fact.get("subject")) for fact in facts if fact.get("type") == "peak"
    }
    intimate_no_peak_subjects = {
        str(fact.get("subject"))
        for fact in facts
        if fact.get("type") == "close_no_peak"
    }
    complete_actor_set = {str(actor) for actor in complete_actors or ()}
    for actor in sorted(complete_actor_set):
        if actor in peak_subjects:
            continue
        state = states.get(actor)
        baselines = _baselines(characters.get(actor))
        if state is None or baselines is None:
            continue
        _book_personal(
            state,
            timestamp=stamp,
            parameter="libido",
            delta=-20,
            formula=F_ACTOR_COMPLETION,
            fact_ref="interval/%s" % segment_id,
            baselines=baselines,
        )
    for actor in sorted({str(a) for a in intimate_actors or ()}):
        if actor in complete_actor_set or actor in intimate_no_peak_subjects:
            continue
        state = states.get(actor)
        baselines = _baselines(characters.get(actor))
        if state is None or baselines is None:
            continue
        _book_personal(
            state,
            timestamp=stamp,
            parameter="libido",
            delta=15,
            formula=F_ACTOR_INTIMATE_NO_COMPLETE,
            fact_ref="interval/%s" % segment_id,
            baselines=baselines,
        )

    shame = select_shame(facts, prior_facts)
    if shame is not None and str(shame[0]["subject"]) in compute_shame:
        shame = None
    if shame is not None:
        fact, formula, nominal = shame
        subject = str(fact["subject"])
        state = states.get(subject)
        baselines = _baselines(characters.get(subject))
        if state is None or baselines is None:
            raise EngineError("invalid_fact", "no param state for %s" % subject)
        _book_personal(
            state,
            timestamp=stamp,
            parameter="shame",
            delta=nominal,
            formula=formula,
            fact_ref=_fact_ref(segment_id, fact["id"]),
            baselines=baselines,
            force=(nominal == 0),
        )

    escalated = _escalated_ids(facts, participants, activity_kind)
    if span > 0:
        for cid, state in states.items():
            if cid in escalated or cid in compute_shame:
                continue
            baselines = _baselines(characters.get(cid))
            if baselines is None:
                continue
            _shame_decay(state, baselines, span, segment_id, stamp)
        _neglect(
            pairs_copy,
            span,
            segment_id,
            stamp,
            interacted=_interacted_pairs(facts),
        )

    personal_out = {}
    originals = personal or {}
    for cid, state in states.items():
        original = originals.get(cid)
        if original is None:
            continue
        if len(state["ledger"]) != len(original.get("ledger") or []):
            personal_out[cid] = state
    pairs_out = pairs_copy if len(pairs_copy.get("ledger") or []) != pairs_before else None
    threats_out = threats if threats != threats_before else None
    return {
        "personal": personal_out,
        "pairs": pairs_out,
        "threats": threats_out,
        "rows": _changed_rows(personal_out, pairs_out),
    }


def tension_amount(threat, now):
    """Live tension contribution of one threat at `now`.

    Resolved threats contribute 0. Before the deadline the contribution
    is the severity base. After it, each elapsed tenth of the allotted
    span adds 5. The allotted span is opened_at → deadline.
    """
    if _resolved_by(threat, now):
        return 0
    base = SEVERITY_BASE.get(threat.get("severity"))
    if base is None:
        return 0
    opened = parse_iso8601(threat.get("opened_at")) if threat.get("opened_at") else None
    deadline = parse_iso8601(threat.get("deadline")) if threat.get("deadline") else None
    if opened is None or deadline is None or now <= deadline:
        return base
    duration = _seconds_between(opened, deadline)
    overdue = _seconds_between(deadline, now)
    if duration <= 0 or overdue <= 0:
        return base
    steps = (overdue * 10) // duration
    return base + 5 * steps


def fact_ref_kind(ref):
    """Return 'check' for a settlement ref, else 'skip'."""
    if isinstance(ref, str) and ref.startswith(SETTLEMENT_REF_PREFIXES):
        return "check"
    return "skip"


def fact_ref_resolves(ref, day_ids, current_id, archive_ids, fact_keys, threat_ids, cycle_ids):
    """True when a settlement fact_ref points at a persisted record."""
    if not isinstance(ref, str):
        return False
    if ref.startswith("interval/"):
        seg = ref[len("interval/") :]
        return seg in day_ids or seg in archive_ids or seg == current_id
    if ref.startswith("facts/"):
        rest = ref[len("facts/") :]
        if "/" not in rest:
            return False
        seg, fid = rest.split("/", 1)
        return (seg, fid) in fact_keys
    if ref.startswith("threats/"):
        tid = ref[len("threats/") :]
        return tid in threat_ids
    if ref.startswith("cycle/"):
        cid = ref[len("cycle/") :]
        return cid in cycle_ids
    return False


def present_roster(segment):
    """Character ids who count as present for an anomaly registration.

    `basis.present` wins, then `present` on the segment. Participants
    are the roster only when neither object carries `present`. A
    present key that exists is the roster even when it is empty.
    """
    basis = segment.get("basis") if isinstance(segment, dict) else None
    found, value = lookup_present(basis, segment if isinstance(segment, dict) else None)
    if found:
        return _id_roster(value)
    if isinstance(segment, dict):
        return _id_roster(segment.get("participants"))
    return []


def perception_sources(character):
    """Q30 ledger source strings seeded from one character file.

    These are the citations a witness's compartment ledger starts
    with. A later ledger row with its own `source` is extra and is
    passed in separately.
    """
    sources = set()
    if not isinstance(character, dict):
        return sources
    profile = character.get("profile")
    if isinstance(profile, dict):
        for name in profile:
            sources.add("profile.%s" % name)
    if "psych_state" in character:
        sources.add("psych_state")
    relations = character.get("relations")
    if isinstance(relations, dict):
        for other_id in relations:
            sources.add("relations.%s" % other_id)
    memory = character.get("memory")
    if isinstance(memory, list):
        for index, entry in enumerate(memory):
            sources.add("memory.%s" % index)
            if isinstance(entry, dict) and entry.get("time") is not None:
                sources.add("memory.%s" % entry.get("time"))
    return sources


def anomaly_ref_resolves(
    ref,
    character,
    ledger_sources,
    day_ids,
    current_id,
    archive_ids,
    fact_keys,
    threat_ids,
    cycle_ids,
):
    """True when a registration's fact reference points at a persisted record.

    A settlement ref (`facts/`, `interval/`, `threats/`, `cycle/`)
    resolves through the same index as a ledger `fact_ref`. A Q30
    perception-ledger source for this witness resolves against the
    character file or against a `source` string on that witness's
    compartment ledger.
    """
    if not isinstance(ref, str) or not ref.strip():
        return False
    sources = perception_sources(character)
    for item in ledger_sources or ():
        if isinstance(item, str) and item:
            sources.add(item)
    if ref in sources:
        return True
    return fact_ref_resolves(
        ref, day_ids, current_id, archive_ids, fact_keys, threat_ids, cycle_ids
    )


def _registration_fact_keys(registration, segment_id, facts):
    """Settlement fact keys plus every id in this document.

    A registration may cite another fact in the same file. That fact
    is not on disk yet, so the write-time index has to include it.
    """
    keys = set()
    if isinstance(registration, dict):
        stored = registration.get("fact_keys")
        if isinstance(stored, (set, list, tuple)):
            keys.update(stored)
    seg = str(segment_id)
    for fact in facts:
        if not isinstance(fact, dict):
            continue
        fid = fact.get("id")
        if isinstance(fid, str) and fid.strip() and "/" not in fid and "\\" not in fid:
            keys.add((seg, fid.strip()))
    return keys


def _id_roster(value):
    if not isinstance(value, list):
        return []
    roster = []
    for item in value:
        if isinstance(item, str) and item.strip() and item.strip() not in roster:
            roster.append(item.strip())
    return roster


def _validate_one_fact(
    fact, index, known, threat_ids, seen, code, registration=None, fact_keys=None
):
    label = "facts[%s]" % index
    require_object(fact, label, code=code)
    peek = fact.get("type")
    extra_keys = ()
    if peek == "stimulus":
        extra_keys = STIMULUS_FACT_KEYS
    elif peek == "anomaly_registration":
        extra_keys = ANOMALY_REGISTRATION_KEYS
    allowed = FACT_KEYS + extra_keys
    unknown = [key for key in fact if key not in allowed]
    if unknown:
        raise EngineError(code, "%s unknown keys: %s" % (label, ", ".join(unknown)))
    fid = nonempty_text(fact.get("id"), "%s.id" % label, code=code)
    if "/" in fid or "\\" in fid:
        raise EngineError(code, "%s.id must not contain a slash" % label)
    if fid in seen:
        raise EngineError(code, "duplicate fact id %s" % fid)
    seen.add(fid)
    ftype = fact.get("type")
    if ftype not in FACT_TYPES:
        raise EngineError(code, "%s.type is not a fact enum" % label)
    cleaned = {"id": fid, "type": ftype}
    if ftype == "anomaly_registration":
        cleaned.update(
            _clean_anomaly_registration(
                fact, label, known, registration, fact_keys, code
            )
        )
        return cleaned
    if ftype in PERSONAL_FACT_TYPES or ftype == "threat_resolved":
        pass
    if ftype in PERSONAL_FACT_TYPES:
        subject = _require_known(fact.get("subject"), "%s.subject" % label, known, code)
        cleaned["subject"] = subject
    if ftype in PAIR_FACT_TYPES:
        src = _require_known(fact.get("from"), "%s.from" % label, known, code)
        dst = _require_known(fact.get("to"), "%s.to" % label, known, code)
        if src == dst:
            raise EngineError(code, "%s from and to are the same" % label)
        cleaned["from"] = src
        cleaned["to"] = dst
    if ftype == "stance":
        src = _require_known(fact.get("from"), "%s.from" % label, known, code)
        dst = _require_known(fact.get("to"), "%s.to" % label, known, code)
        if src == dst:
            raise EngineError(code, "%s from and to are the same" % label)
        stance = fact.get("stance")
        if stance not in STANCE_VALUES:
            raise EngineError(code, "%s.stance is not a stance enum" % label)
        cleaned["from"] = src
        cleaned["to"] = dst
        cleaned["stance"] = stance
    if ftype == "submission":
        grade = fact.get("grade")
        if grade not in SUBMISSION_CLAUSES:
            raise EngineError(code, "%s.grade is not a submission grade" % label)
        cleaned["grade"] = grade
    if ftype == "coerced_supplement":
        grade = fact.get("grade")
        if grade not in COERCED_SUPPLEMENT_CLAUSES:
            raise EngineError(
                code, "%s.grade must be a supplement increment 2 or 4" % label
            )
        cleaned["grade"] = grade
    if ftype == "care_or_confide":
        authenticity = fact.get("authenticity")
        if authenticity not in CARE_AUTHENTICITY_VALUES:
            raise EngineError(
                code, "%s.authenticity must be genuine or performed" % label
            )
        if authenticity == "performed":
            raise EngineError(
                "fact_not_genuine",
                "%s care_or_confide is a performed pretext" % label,
            )
        cleaned["authenticity"] = authenticity
    if ftype == "peak":
        form = fact.get("subject_form")
        if form not in subject_forms():
            raise EngineError(code, "%s.subject_form must be one of: %s" % (label, ", ".join(subject_forms())))
        cleaned["subject_form"] = form
    if ftype == "exposure":
        site = fact.get("site")
        if site not in exposure_sites():
            raise EngineError(code, "%s.site is not an exposure enum" % label)
        cleaned["site"] = site
        cleaned["witnesses"] = _id_list(
            fact.get("witnesses"), "%s.witnesses" % label, code, allow_unknown=True
        )
    if ftype in ("peak", "close_no_peak", "tease_or_touch", "exposure", "stimulus"):
        participants = fact.get("participants")
        if participants is None:
            participants = [cleaned["subject"]]
        cleaned["participants"] = _id_list(
            participants, "%s.participants" % label, code, known=known
        )
    if ftype == "exposure":
        witnesses = set(cleaned.get("witnesses") or [])
        missing = [
            pid
            for pid in cleaned["participants"]
            if pid != cleaned["subject"] and pid not in witnesses
        ]
        if missing:
            raise EngineError(
                code,
                "%s participants not listed as witnesses: %s"
                % (label, ", ".join(missing)),
            )
    if ftype == "stimulus":
        duration = fact.get("duration_min")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) or duration <= 0:
            raise EngineError(code, "%s.duration_min must be a number > 0" % label)
        cleaned["duration_min"] = duration
        asleep = fact.get("asleep")
        if type(asleep) is not bool:
            raise EngineError(code, "%s.asleep must be a boolean" % label)
        cleaned["asleep"] = asleep
        cleaned["channels"] = validate_stimulus_channels(fact, label, code)
        if "offset_min" in fact:
            offset = fact.get("offset_min")
            if isinstance(offset, bool) or not isinstance(offset, (int, float)) or offset < 0:
                raise EngineError(code, "%s.offset_min must be a number >= 0" % label)
            cleaned["offset_min"] = offset
        if "subject_form" in fact:
            form = fact.get("subject_form")
            if form not in subject_forms():
                raise EngineError(code, "%s.subject_form must be one of: %s" % (label, ", ".join(subject_forms())))
            cleaned["subject_form"] = form
        if "scene_tension" in fact:
            cleaned["scene_tension"] = fact["scene_tension"]
        if "track_developed" in fact:
            cleaned["track_developed"] = bool(fact["track_developed"])
    if ftype == "threat":
        tid = nonempty_text(fact.get("threat_id"), "%s.threat_id" % label, code=code)
        if tid in threat_ids:
            raise EngineError(code, "duplicate threat_id %s" % tid)
        severity = fact.get("severity")
        if severity not in SEVERITY_BASE:
            raise EngineError(code, "%s.severity is not severe, moderate or minor" % label)
        deadline = nonempty_text(fact.get("deadline"), "%s.deadline" % label, code=code)
        if parse_iso8601(deadline) is None:
            raise EngineError(code, "%s.deadline must be ISO-8601" % label)
        cleaned["threat_id"] = tid
        cleaned["severity"] = severity
        cleaned["deadline"] = deadline
        threat_ids.add(tid)
    if ftype == "threat_resolved":
        tid = nonempty_text(fact.get("threat_id"), "%s.threat_id" % label, code=code)
        if tid not in threat_ids:
            raise EngineError(code, "unknown threat_id %s" % tid)
        cleaned["threat_id"] = tid
    return cleaned


def _nominal_clauses(fact):
    ftype = fact["type"]
    if ftype == "peak":
        clauses = [F_PEAK]
        booking = peak_booking(fact.get("subject_form"))
        if booking:
            clauses.append(str(booking.get("formula") or F_ACTOR_PEAK))
        return clauses
    if ftype == "close_no_peak":
        return [F_INTIMATE_NO_PEAK]
    if ftype == "tease_or_touch":
        return [F_TEASE]
    if ftype == "pleasure_interrupted":
        return [F_PLEASURE_CUT]
    if ftype in ("anomaly", "anomaly_conclusive"):
        return []  # alertness sealed
    if ftype == "anomaly_registration":
        suspicion = (
            F_SUS_DIRECT if fact.get("classification") == "direct" else F_SUS_INDIRECT
        )
        return [suspicion]
    if ftype in ("threat", "threat_resolved"):
        return []  # personal tension retired
    if ftype == "submission":
        return [SUBMISSION_CLAUSES[fact["grade"]][1]]
    if ftype == "coerced_supplement":
        return [COERCED_SUPPLEMENT_CLAUSES[fact["grade"]][1]]
    if ftype in PAIR_CLAUSES:
        return [PAIR_CLAUSES[ftype][2]]
    return []


def _open_character(
    state,
    character,
    baselines,
    *,
    segment_id,
    timestamp,
    t_last,
    t_end,
    total,
    gap,
    body,
    activity_kind,
    entering_sleep,
):
    ref = "interval/%s" % segment_id
    if total > 0:
        _accrue_libido(state, character, baselines, total, timestamp, ref)
        _ovulation(state, character, baselines, t_last, t_end, timestamp, segment_id)
        # v2.1: personal alertness sealed; production stopped (no decay booking).
    if gap > 0:
        _shame_decay(state, baselines, gap, segment_id, timestamp)
        _pleasure_decay(state, baselines, gap, segment_id, timestamp)
    if body > 0 and activity_kind:
        _fatigue_body(
            state,
            baselines,
            body,
            activity_kind,
            entering_sleep,
            timestamp,
            ref,
        )


def _open_tension(state, baselines, threats, cid, now, timestamp):
    # v2.1: personal tension production retired (threat registry no longer books); tension is a scene property。
    return
    if not threats:
        return
    for threat in threats:
        if str(threat.get("subject")) != str(cid):
            continue
        new_amount = tension_amount(threat, now)
        old = int(threat.get("booked") or 0)
        delta = new_amount - old
        if delta == 0:
            continue
        applied = _book_personal(
            state,
            timestamp=timestamp,
            parameter="tension",
            delta=delta,
            formula=SEALED_TENSION,
            fact_ref="threats/%s" % threat.get("threat_id"),
            baselines=baselines,
        )
        if applied == 0:
            continue
        threat["booked"] = old + applied
        threat["_dirty"] = True


# v2.2 libido hybrid curve (user ruling 2026-12-22): below the seam
# at 50 growth is exponential dL/dt = k(L + L0) (slow at low values),
# at/above 50 linear at the seam rate r = k(50 + L0) (rate-continuous,
# no high-end snowball). k = B/T with B chosen so 0 -> 100 takes
# exactly T hours: T=24 vigorous (baseline >= 65), T=36 normal.
# Cap is 100 for both types. Jump terms (peak -20 etc.) are
# unchanged; growth resumes from the post-jump position.
LIBIDO_SEAM = 50.0
LIBIDO_L0 = 100.0 / (math.e ** 2 - 1)
LIBIDO_B = math.log((LIBIDO_SEAM + LIBIDO_L0) / LIBIDO_L0) + (
    (100.0 - LIBIDO_SEAM) / (LIBIDO_SEAM + LIBIDO_L0)
)
LIBIDO_T_HIGH = 24.0
LIBIDO_T_NORMAL = 36.0


def libido_curve_advance(value, hours, total_hours):
    """Exact hybrid-curve value after `hours` from `value` (float).

    Closed form; an interval crossing the seam splits into the
    exponential leg up to 50 and the linear leg after it. Capped
    at 100, floored at 0.
    """
    if hours <= 0:
        return float(value)
    k = LIBIDO_B / float(total_hours)
    level = float(value)
    remaining = float(hours)
    if level < LIBIDO_SEAM:
        t_seam = math.log((LIBIDO_SEAM + LIBIDO_L0) / (level + LIBIDO_L0)) / k
        if remaining < t_seam:
            return (level + LIBIDO_L0) * math.exp(k * remaining) - LIBIDO_L0
        remaining -= t_seam
        level = LIBIDO_SEAM
    rate = k * (LIBIDO_SEAM + LIBIDO_L0)
    return min(100.0, level + rate * remaining)


def _accrue_libido(state, character, baselines, seconds, timestamp, ref):
    base = int(baselines.get("libido") or 0)
    if base >= 65:
        total_hours, formula = LIBIDO_T_HIGH, F_LIBIDO_HIGH
    else:
        total_hours, formula = LIBIDO_T_NORMAL, F_LIBIDO_NORMAL
    if seconds <= 0:
        return
    current = int(state["current"].get("libido") or 0)
    if current >= 100:
        return
    exact = libido_curve_advance(current, seconds / HOUR, total_hours)
    # Integer ledger, same rounding as the old linear drift (half
    # away from zero, no remainder carry between intervals).
    delta = int(math.floor(exact - current + 0.5))
    if delta <= 0:
        return
    _book_personal(
        state,
        timestamp=timestamp,
        parameter="libido",
        delta=delta,
        formula=formula,
        fact_ref=ref,
        baselines=baselines,
    )


def _ovulation(state, character, baselines, t_last, t_end, timestamp, segment_id):
    params = character.get("params") if isinstance(character, dict) else None
    if not isinstance(params, dict):
        return
    cycle = params.get("cycle")
    if type(cycle) is not int or cycle < 1:
        return
    anchor = _cycle_anchor(state, params, t_last)
    if anchor is None:
        return
    net = _ovulation_net(state["ledger"])
    end_in = _in_ovulation(t_end, anchor, cycle)
    if end_in and net < 10:
        _book_personal(
            state,
            timestamp=timestamp,
            parameter="libido",
            delta=10 - net,
            formula=F_CYCLE,
            fact_ref="cycle/%s" % state.get("character_id"),
            baselines=baselines,
        )
        return
    if not end_in and net > 0:
        _book_personal(
            state,
            timestamp=timestamp,
            parameter="libido",
            delta=-net,
            formula=F_CYCLE_REVOKE,
            fact_ref="cycle/%s" % state.get("character_id"),
            baselines=baselines,
        )
        return
    if not end_in and net == 0 and _window_intersects(t_last, t_end, anchor, cycle):
        _book_personal(
            state,
            timestamp=timestamp,
            parameter="libido",
            delta=10,
            formula=F_CYCLE,
            fact_ref="cycle/%s" % state.get("character_id"),
            baselines=baselines,
        )
        net_after = _ovulation_net(state["ledger"])
        if net_after > 0:
            _book_personal(
                state,
                timestamp=timestamp,
                parameter="libido",
                delta=-net_after,
                formula=F_CYCLE_REVOKE,
                fact_ref="cycle/%s" % state.get("character_id"),
                baselines=baselines,
            )


def _alert_decay(state, baselines, seconds, timestamp, ref):
    pool = _decay_pool(state["ledger"])
    if pool <= 0 or seconds <= 0:
        return
    current = int(state["current"].get("alertness") or 0)
    floor = int(baselines.get("alertness") or 0)
    room = current - floor
    if room <= 0:
        return
    raw = _scale(5, seconds, HOUR)
    amount = min(pool, raw, room)
    if amount <= 0:
        return
    _book_personal(
        state,
        timestamp=timestamp,
        parameter="alertness",
        delta=-amount,
        formula=SEALED_ALERT_DECAY,
        fact_ref=ref,
        baselines=baselines,
    )


def _fatigue_body(state, baselines, seconds, activity, entering_sleep, timestamp, ref):
    if activity == "sleep":
        if entering_sleep:
            _book_sleep_onset(state, baselines, timestamp, ref)
        rate, formula = _sleep_recovery(int(state["current"].get("sleepiness") or 0))
        delta = _scale(rate, seconds, HOUR)
        if delta == 0:
            return
        _book_personal(
            state,
            timestamp=timestamp,
            parameter="fatigue",
            delta=delta,
            formula=formula,
            fact_ref=ref,
            baselines=baselines,
        )
        return
    rate, formula = _wake_rate(activity, int(state["current"].get("libido") or 0))
    if rate is None:
        return
    delta = _scale(rate, seconds, HOUR)
    if delta == 0:
        return
    _book_personal(
        state,
        timestamp=timestamp,
        parameter="fatigue",
        delta=delta,
        formula=formula,
        fact_ref=ref,
        baselines=baselines,
    )


def _book_sleep_onset(state, baselines, timestamp, ref):
    fatigue = int(state["current"].get("fatigue") or 0)
    base = int(baselines.get("sleepiness") or 0)
    # v2.1: onset value = baseline + fatigue x 0.3 (tension/alertness sealed out)。
    adjustment = _div_round(fatigue * 3, 10)
    target = base + adjustment
    if target < PARAM_MIN:
        target = PARAM_MIN
    if target > PARAM_MAX:
        target = PARAM_MAX
    current = int(state["current"].get("sleepiness") or 0)
    _book_personal(
        state,
        timestamp=timestamp,
        parameter="sleepiness",
        delta=target - current,
        formula=F_SLEEP_ONSET,
        fact_ref=ref,
        baselines=baselines,
    )




def _pleasure_decay(state, baselines, seconds, segment_id, timestamp):
    """v2.1: pleasure decays -5/min across segment gaps to 0."""
    current = int(state["current"].get("pleasure") or 0)
    if current <= 0 or seconds <= 0:
        return
    amount = min(current, round(seconds / 60 * 5))
    if amount <= 0:
        return
    _book_personal(
        state, timestamp=timestamp, parameter="pleasure", delta=-amount,
        formula=F_PLEASURE_DECAY_DRIFT,
        fact_ref="interval/%s" % segment_id, baselines=baselines,
    )


def _shame_decay(state, baselines, seconds, segment_id, timestamp):
    delta = _scale(-10, seconds, HOUR)
    if delta == 0:
        return
    _book_personal(
        state,
        timestamp=timestamp,
        parameter="shame",
        delta=delta,
        formula=F_SHAME_DECAY,
        fact_ref="interval/%s" % segment_id,
        baselines=baselines,
    )


def _neglect(pairs_state, seconds, segment_id, timestamp, interacted):
    # v2.1: intimacy sealed; neglect decay stopped。
    return
    days = seconds // DAY
    if days <= 0:
        return
    current = pairs_state.get("current") or {}
    pairs = []
    for src, targets in current.items():
        if not isinstance(targets, dict):
            continue
        for dst in targets:
            pairs.append((str(src), str(dst)))
    for src, dst in pairs:
        if (src, dst) in interacted:
            continue
        _book_pair(
            pairs_state,
            timestamp=timestamp,
            src=src,
            dst=dst,
            parameter="intimacy",
            delta=-int(days),
            formula=SEALED_NEGLECT,
            fact_ref="interval/%s" % segment_id,
        )


def _apply_event(states, pairs_state, characters, fact, segment_id, stamp):
    ftype = fact["type"]
    ref = _fact_ref(segment_id, fact["id"])
    if ftype == "stimulus":
        return
    if ftype == "peak":
        subject = str(fact["subject"])
        state = states.get(subject)
        baselines = _baselines(characters.get(subject))
        if state is None or baselines is None:
            raise EngineError("invalid_fact", "no param state for %s" % subject)
        _book_personal(
            state,
            timestamp=stamp,
            parameter="libido",
            delta=-20,
            formula=F_PEAK,
            fact_ref=ref,
            baselines=baselines,
        )
        booking = peak_booking(fact.get("subject_form"))
        if booking:
            _book_personal(
                state,
                timestamp=stamp,
                parameter=str(booking.get("parameter") or "fatigue"),
                delta=booking.get("delta") or 0,
                formula=str(booking.get("formula") or F_ACTOR_PEAK),
                fact_ref=ref,
                baselines=baselines,
            )
        return
    if ftype == "close_no_peak":
        _personal_delta(states, characters, fact, "libido", 15, F_INTIMATE_NO_PEAK, stamp, ref)
        return
    if ftype == "tease_or_touch":
        _personal_delta(states, characters, fact, "libido", 5, F_TEASE, stamp, ref)
        return
    if ftype == "pleasure_interrupted":
        _personal_delta(states, characters, fact, "libido", 10, F_PLEASURE_CUT, stamp, ref)
        return
    if ftype in ("anomaly", "anomaly_conclusive"):
        # Alertness sealed; anomaly facts no longer book alertness.
        return
    if ftype == "anomaly_registration":
        _apply_registration(states, pairs_state, characters, fact, stamp, ref)
        return
    if ftype in ("submission", "coerced_supplement"):
        clauses = (
            SUBMISSION_CLAUSES if ftype == "submission"
            else COERCED_SUPPLEMENT_CLAUSES
        )
        delta, formula = clauses[fact["grade"]]
        _book_pair(
            pairs_state,
            timestamp=stamp,
            src=str(fact["from"]),
            dst=str(fact["to"]),
            parameter="obedience",
            delta=delta,
            formula=formula,
            fact_ref=ref,
        )
        return
    if ftype in PAIR_CLAUSES:
        param, delta, formula = PAIR_CLAUSES[ftype]
        if param == "intimacy":
            return  # v2.1: intimacy sealed; production stopped
        _book_pair(
            pairs_state,
            timestamp=stamp,
            src=str(fact["from"]),
            dst=str(fact["to"]),
            parameter=param,
            delta=delta,
            formula=formula,
            fact_ref=ref,
        )


def _apply_registration(states, pairs_state, characters, fact, stamp, ref):
    """Book the witness's +15 and the classification's suspicion clause.

    statement_contradiction is conclusive and stays out of the decay pool. Every other
    vocabulary tag books the decaying anomaly clause. Classification
    is taken from the entry. indirect is +5 and direct is +15. The pair is
    witness → `to`.
    """
    witness = str(fact["witness"])
    if fact.get("conclusive"):
        formula = SEALED_ALERT_SOLID
    else:
        formula = SEALED_ALERT_ANOMALY
    # v2.1: alertness sealed; registry books suspicion only。
    if fact.get("classification") == "direct":
        delta, sus = 15, F_SUS_DIRECT
    else:
        delta, sus = 5, F_SUS_INDIRECT
    _book_pair(
        pairs_state,
        timestamp=stamp,
        src=witness,
        dst=str(fact["to"]),
        parameter="suspicion",
        delta=delta,
        formula=sus,
        fact_ref=ref,
    )


def _book_named(states, characters, cid, parameter, delta, formula, stamp, ref):
    state = states.get(str(cid))
    baselines = _baselines(characters.get(str(cid)))
    if state is None or baselines is None:
        raise EngineError("invalid_fact", "no param state for %s" % cid)
    _book_personal(
        state,
        timestamp=stamp,
        parameter=parameter,
        delta=delta,
        formula=formula,
        fact_ref=ref,
        baselines=baselines,
    )


def _clean_anomaly_registration(fact, label, known, registration, fact_keys, code):
    """Check one registration. Return the stored fields, including the stamp.

    Tag first, so a word outside the vocabulary is `anomaly_tag_unknown`
    even when another field is also wrong. Presence, the classification
    enum, and the fact reference are the other checks. `conclusive` is
    stamped from the tag and is not an input.
    """
    tag = fact.get("tag")
    if tag not in ANOMALY_TAGS:
        shown = tag if isinstance(tag, str) and tag.strip() else "(missing)"
        raise EngineError(
            "anomaly_tag_unknown",
            "%s.tag %s is not in the anomaly vocabulary" % (label, shown),
        )
    witness = _require_known(fact.get("witness"), "%s.witness" % label, known, code)
    roster = []
    if isinstance(registration, dict):
        roster = list(registration.get("present") or [])
    if witness not in roster:
        raise EngineError(code, "%s.witness is not present" % label)
    classification = fact.get("classification")
    if classification not in ANOMALY_CLASSES:
        raise EngineError(
            code, "%s.classification must be indirect or direct" % label
        )
    target = _require_known(fact.get("to"), "%s.to" % label, known, code)
    if target == witness:
        raise EngineError(code, "%s witness and to are the same" % label)
    ref = nonempty_text(fact.get("fact_ref"), "%s.fact_ref" % label, code=code)
    if not _registration_ref_ok(ref, witness, registration, fact_keys):
        raise EngineError(code, "%s.fact_ref does not resolve" % label)
    return {
        "witness": witness,
        "tag": tag,
        "fact_ref": ref,
        "classification": classification,
        "to": target,
        "conclusive": tag in CONCLUSIVE_ANOMALY_TAGS,
    }


def _registration_ref_ok(ref, witness, registration, fact_keys):
    reg = registration if isinstance(registration, dict) else {}
    characters = reg.get("characters") if isinstance(reg.get("characters"), dict) else {}
    ledgers = reg.get("ledger_sources") if isinstance(reg.get("ledger_sources"), dict) else {}
    index = reg.get("index") if isinstance(reg.get("index"), dict) else {}
    keys = set(fact_keys or ())
    stored = index.get("fact_keys")
    if isinstance(stored, (set, list, tuple)):
        keys.update(stored)
    return anomaly_ref_resolves(
        ref,
        characters.get(witness),
        ledgers.get(witness),
        index.get("day_ids") or set(),
        index.get("current_id"),
        index.get("archive_ids") or set(),
        keys,
        index.get("threat_ids") or set(),
        index.get("cycle_ids") or set(),
    )


def _personal_delta(states, characters, fact, parameter, delta, formula, stamp, ref):
    subject = str(fact["subject"])
    state = states.get(subject)
    baselines = _baselines(characters.get(subject))
    if state is None or baselines is None:
        raise EngineError("invalid_fact", "no param state for %s" % subject)
    _book_personal(
        state,
        timestamp=stamp,
        parameter=parameter,
        delta=delta,
        formula=formula,
        fact_ref=ref,
        baselines=baselines,
    )


def _apply_threat_fact(threats, fact, segment_id, stamp):
    if fact["type"] == "threat":
        threats.append(
            {
                "threat_id": fact["threat_id"],
                "subject": fact["subject"],
                "severity": fact["severity"],
                "opened_at": stamp,
                "deadline": fact["deadline"],
                "resolved_at": None,
                "booked": 0,
                "fact_ref": _fact_ref(segment_id, fact["id"]),
            }
        )
        return
    if fact["type"] == "threat_resolved":
        for threat in threats:
            if str(threat.get("threat_id")) == str(fact["threat_id"]):
                threat["resolved_at"] = stamp
                return
        raise EngineError("invalid_fact", "unknown threat_id %s" % fact["threat_id"])


def _book_personal(state, *, timestamp, parameter, delta, formula, fact_ref, baselines, force=False):
    if parameter not in PERSONAL_PARAMS:
        raise EngineError("invalid_fact", "not a personal param: %s" % parameter)
    current = state["current"]
    old = int(current.get(parameter) or 0)
    new = old + int(delta)
    if new < PARAM_MIN:
        new = PARAM_MIN
    if new > PARAM_MAX:
        new = PARAM_MAX
    if parameter == "shame":
        floor = int(baselines.get("shame") or 0)
        if new < floor:
            new = floor
    applied = new - old
    if applied == 0 and not force:
        return 0
    state["ledger"].append(
        {
            "timestamp": timestamp,
            "parameter": parameter,
            "delta": applied,
            "formula": formula,
            "fact_ref": fact_ref,
        }
    )
    current[parameter] = new
    return applied


def _book_pair(state, *, timestamp, src, dst, parameter, delta, formula, fact_ref):
    constants = (state.get("constants") or {}).get(src) or {}
    if parameter in (constants.get(dst) or {}):
        raise EngineError(
            "pair_constant",
            "pair %s -> %s %s is constant" % (src, dst, parameter),
        )
    if parameter not in PAIR_PARAMS:
        raise EngineError("invalid_fact", "not a pair param: %s" % parameter)
    current = state.setdefault("current", {})
    current.setdefault(src, {})
    new_cell = dst not in current[src]
    cell = current[src].setdefault(dst, {name: 0 for name in PAIR_PARAMS})
    for name in PAIR_PARAMS:
        cell.setdefault(name, 0)
    old = int(cell.get(parameter) or 0)
    new = old + int(delta)
    if new < PARAM_MIN:
        new = PARAM_MIN
    if new > PARAM_MAX:
        new = PARAM_MAX
    applied = new - old
    if applied == 0:
        # A brand-new cell with no applied delta has no ledger row. Leaving
        # it would make replay diverge from current.
        if new_cell:
            del current[src][dst]
            if not current[src]:
                del current[src]
        return 0
    state.setdefault("ledger", []).append(
        {
            "timestamp": timestamp,
            "from": src,
            "to": dst,
            "parameter": parameter,
            "delta": applied,
            "formula": formula,
            "fact_ref": fact_ref,
        }
    )
    cell[parameter] = new
    return applied


def _wake_rate(activity, libido):
    if activity in ("office", "leisure_scene"):
        return 2, F_FATIGUE_LIGHT
    if activity in ("exercise", "housework"):
        return 5, F_FATIGUE_MED
    if activity == "intimate":
        if libido >= 80:
            return 5, F_FATIGUE_INTIMATE_HIGH
        if libido >= 60:
            return 7, F_FATIGUE_INTIMATE_MID
        return 10, F_FATIGUE_INTIMATE
    return None, None


def _sleep_recovery(sleep_value):
    if sleep_value >= 60:
        return -10, F_FATIGUE_SLEEP_DEEP
    if sleep_value >= 40:
        return -7, F_FATIGUE_SLEEP_MID
    return -5, F_FATIGUE_SLEEP_LIGHT


def _cycle_anchor(state, params, t_last):
    raw = params.get("cycle_anchor")
    parsed = parse_iso8601(raw) if isinstance(raw, str) else None
    if parsed is not None:
        return parsed
    stored = state.get("cycle_anchor")
    parsed = parse_iso8601(stored) if isinstance(stored, str) else None
    if parsed is not None:
        return parsed
    state["cycle_anchor"] = _stamp(t_last)
    return t_last


def _ovulation_net(ledger):
    total = 0
    for row in ledger:
        if row.get("parameter") != "libido":
            continue
        if row.get("formula") in (F_CYCLE, F_CYCLE_REVOKE):
            total += int(row.get("delta") or 0)
    return total


def _in_ovulation(moment, anchor, length):
    day = _cycle_day(moment, anchor, length)
    return 12 <= day <= 16


def _cycle_day(moment, anchor, length):
    elapsed = _seconds_between(anchor, moment)
    if elapsed < 0:
        elapsed = 0
    days = elapsed // DAY
    return (days % length) + 1


def _window_intersects(t0, t1, anchor, length):
    if t1 <= t0:
        return False
    start_index = _seconds_between(anchor, t0) // DAY // length - 1
    end_index = _seconds_between(anchor, t1) // DAY // length + 1
    if start_index < -1:
        start_index = -1
    for k in range(int(start_index), int(end_index) + 1):
        w0 = 11 + k * length
        w1 = 16 + k * length
        left = _seconds_between(anchor, t0)
        right = _seconds_between(anchor, t1)
        win_left = w0 * DAY
        win_right = w1 * DAY
        if win_left < right and win_right > left:
            return True
    return False


def _decay_pool(ledger):
    total = 0
    for row in ledger:
        if row.get("parameter") != "alertness":
            continue
        if row.get("formula") == SEALED_ALERT_ANOMALY:
            total += int(row.get("delta") or 0)
        elif row.get("formula") == SEALED_ALERT_DECAY:
            total += int(row.get("delta") or 0)
    return total if total > 0 else 0


def _outsider_witnesses(fact, insiders):
    # A participant is a witness like anyone else present. Only the
    # subject themself and prior insiders are not outsiders.
    subject = str(fact["subject"])
    known = insiders.get(subject, set())
    outsiders = []
    seen = set()
    for witness in fact.get("witnesses") or []:
        wid = str(witness)
        if wid in seen or wid == subject or wid in known:
            continue
        seen.add(wid)
        outsiders.append(wid)
    return outsiders


def _link_insiders(insiders, fact):
    ids = set(str(pid) for pid in (fact.get("participants") or []))
    if fact.get("subject"):
        ids.add(str(fact["subject"]))
    for src in ids:
        for dst in ids:
            if src == dst:
                continue
            insiders.setdefault(src, set()).add(dst)


def _escalated_ids(facts, participants, activity_kind):
    escalated = set()
    if activity_kind == "intimate":
        escalated.update(participants)
    for fact in facts:
        if fact.get("type") not in ESCALATED_FACT_TYPES:
            continue
        escalated.update(_mentioned(fact))
    return escalated


def _interacted_pairs(facts):
    found = set()
    for fact in facts:
        ids = _mentioned(fact)
        for src in ids:
            for dst in ids:
                if src != dst:
                    found.add((src, dst))
    return found


def _mentioned(fact):
    ids = set()
    for key in ("subject", "from", "to", "witness"):
        if fact.get(key):
            ids.add(str(fact[key]))
    for key in ("participants", "witnesses"):
        for item in fact.get(key) or []:
            ids.add(str(item))
    return ids


def _resolved_by(threat, now):
    raw = threat.get("resolved_at")
    if not raw:
        return False
    parsed = parse_iso8601(raw)
    if parsed is None:
        return False
    return parsed <= now


def _baselines(character):
    if not isinstance(character, dict):
        return None
    params = character.get("params")
    if not isinstance(params, dict):
        return None
    baselines = params.get("baselines")
    if not isinstance(baselines, dict):
        return None
    return baselines


def _is_personal_state(state):
    return (
        isinstance(state, dict)
        and state.get("owned_by") == "engine"
        and isinstance(state.get("current"), dict)
        and isinstance(state.get("ledger"), list)
    )


def _copy_states(personal):
    copied = {}
    for cid, state in (personal or {}).items():
        if _is_personal_state(state):
            copied[str(cid)] = copy.deepcopy(state)
    return copied


def _empty_pairs():
    return {"owned_by": "engine", "current": {}, "ledger": [], "constants": {}}


def _changed_rows(personal_out, pairs_out):
    rows = []
    for state in (personal_out or {}).values():
        rows.extend(state.get("ledger") or [])
    if pairs_out:
        rows.extend(pairs_out.get("ledger") or [])
    return rows


def _threats_dirty(threats):
    return any(item.get("_dirty") for item in (threats or []))


def _fact_ref(segment_id, fact_id):
    return "facts/%s/%s" % (segment_id, fact_id)


def _require_known(value, what, known, code):
    text = nonempty_text(value, what, code=code)
    if text not in known:
        raise EngineError(code, "%s is not a character id" % what)
    return text


def _id_list(value, what, code, known=None, allow_unknown=False):
    items = require_list(value if value is not None else [], what, code=code)
    out = []
    for i, item in enumerate(items):
        text = nonempty_text(item, "%s[%s]" % (what, i), code=code)
        if known is not None and not allow_unknown and text not in known:
            raise EngineError(code, "%s[%s] is not a character id" % (what, i))
        out.append(text)
    return out


def _seconds_between(start, end):
    return int(round((end - start).total_seconds()))


def _scale(rate, seconds, per):
    """Integer rate × seconds / per, rounded half away from zero."""
    if seconds <= 0 or rate == 0 or per <= 0:
        return 0
    return _div_round(int(rate) * int(seconds), int(per))


def _div_round(num, den):
    if den <= 0:
        return 0
    sign = 1 if num >= 0 else -1
    num = abs(int(num))
    quot, rem = divmod(num, den)
    if rem * 2 >= den:
        quot += 1
    return sign * quot


def _stamp(moment):
    text = moment.isoformat()
    if text.endswith("+00:00"):
        return text
    return text
