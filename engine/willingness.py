"""Willingness ledger, command delay, resistance tags, and effect bands.

The only manual input is base_attitude (20/40/60/80/100) plus a citation.
Every other term is computed from current parameter values. Shame and
fatigue terms are already signed (zero or negative). The total adds
those signed terms once. It does not subtract them a second time.

Effect-band numbers are published for readers. They are not written
back onto the ledger, and they are not folded into the V3 pleasure
quotient.
"""

from __future__ import annotations

from fractions import Fraction

from engine.errors import EngineError


PERSONAL_NAMES = (
    "libido",
    "shame",
    "fatigue",
    "sleepiness",
    "alertness",
    "tension",
    "pleasure",
)
PAIR_NAMES = ("obedience", "intimacy", "suspicion")
BASE_ATTITUDES = (20, 40, 60, 80, 100)
PASS_TENTHS = 600
TERM_NAMES = (
    "base_attitude",
    "obedience_term",
    "intimacy_term",
    "libido_term",
    "pleasure_term",
    "tension_term",
    "shame_term",
    "fatigue_term",
)

RESISTANCE_TAGS = {
    -10: "resistance_band-10",
    -20: "resistance_band-20",
    -30: "resistance_band-30",
    -40: "resistance_band-40",
}

# Tag names for bands whose table cell says label and nothing numeric.
# The string is the program's name. A generator presents it unchanged.
BAND_TAGS = {
    ("libido", "80-100"): "label:libido80-100",
    ("fatigue", "60-79"): "label:fatigue60-79",
    ("fatigue", "80-100"): "label:fatigue80-100",
    ("tension", "30-49"): "label:tension30-49",
    ("tension", "70-100"): "label:tension70-100",
    ("pleasure", "30-59"): "label:pleasure30-59",
    ("pleasure", "60-79"): "label:pleasure60-79",
    ("pleasure", "80-99"): "label:pleasure80-99",
    ("suspicion", "0-19"): "label:suspicion0-19",
    ("suspicion", "20-39"): "label:suspicion20-39",
    ("suspicion", "40-59"): "label:suspicion40-59",
    ("suspicion", "60-79"): "label:suspicion60-79",
    ("suspicion", "80-100"): "label:suspicion80-100",
}


def empty_personal():
    return {name: 0 for name in PERSONAL_NAMES}


def tenths_number(tenths):
    """Integer when the tenth is 0, otherwise one decimal as a float."""
    if tenths % 10 == 0:
        return tenths // 10
    return tenths / 10


def _json_number(value):
    if isinstance(value, Fraction):
        if value.denominator == 1:
            return int(value)
        return float(value)
    return value


def _public_modifiers(modifiers):
    return {key: _json_number(value) for key, value in modifiers.items()}


def require_base_attitude(value, what, code):
    if type(value) is not int or value not in BASE_ATTITUDES:
        raise EngineError(
            code,
            "%s must be 20, 40, 60, 80, or 100" % what,
        )
    return value


def require_citations(citations, what, code):
    if not isinstance(citations, list) or len(citations) == 0:
        raise EngineError(code, "%s must be a non-empty list" % what)
    for i, cite in enumerate(citations):
        if not isinstance(cite, str) or not cite.strip():
            raise EngineError(code, "%s[%s] is empty" % (what, i))
    return citations


def shame_parts(shame, libido):
    """Return (raw band, libido compensation, signed term).

    The term is raw + compensation, then clamped so it is not positive.
    Compensation is still reported when the clamp drops it.
    """
    if shame >= 80:
        raw = -40
    elif shame >= 60:
        raw = -30
    elif shame >= 40:
        raw = -20
    elif shame >= 20:
        raw = -10
    else:
        raw = 0
    if libido >= 80:
        compensation = 10
    elif libido >= 60:
        compensation = 5
    else:
        compensation = 0
    net = raw + compensation
    if net > 0:
        net = 0
    return raw, compensation, net


def resistance_tag(raw_band):
    """Program tier for a pre-compensation shame band, or None."""
    return RESISTANCE_TAGS.get(raw_band)


def contest_obedience_term(obedience):
    """Obedience term g(O) of the v1.99 contest probability.

    Piecewise: slope 1.0 per point up to 50, 0.4 above — obedience
    weighs most in the range the cast actually occupies, while the
    anchor endpoints (O=20 -> 12.5, O=100 -> 62.5) stay fixed.
    """
    o = float(obedience)
    if o <= 50:
        return 12.5 + (o - 20) * 1.0
    return 42.5 + (o - 50) * 0.4


def contest_probability(libido, obedience, base_actor, base_protagonist):
    """Protagonist win probability (%) in one beat contest (v1.99).

    Each parameter enters exactly once, no cross terms, no
    resistance value. Anchors (base_protagonist=20, base_actor=100):
    libido 50 / obedience 20 -> 60; libido 100 -> 40;
    obedience 100 -> 10. Clamped to [2, 95].
    """
    p = (
        92.5
        - 0.4 * float(libido)
        - contest_obedience_term(obedience)
        - 0.5 * (float(base_actor) - 100)
        + 0.5 * (float(base_protagonist) - 20)
    )
    return max(2.0, min(95.0, p))


def ledger(
    *,
    base_attitude,
    personal,
    obedience=None,
    intimacy=None,
    intimate=False,
    in_progress=False,
    task_or_remedy=False,
):
    """Compute one actor's willingness toward one behavior.

    `obedience` and `intimacy` are the directed currents toward the
    initiator. None means there is no initiator, and both pair terms
    are 0 (they are not read as a missing cell of 0).
    """
    personal = personal or empty_personal()
    libido = int(personal.get("libido") or 0)
    pleasure = int(personal.get("pleasure") or 0)
    tension = int(personal.get("tension") or 0)
    shame = int(personal.get("shame") or 0)
    fatigue = int(personal.get("fatigue") or 0)

    if obedience is None:
        obey_tenths = 0
        obey_value = None
    else:
        obey_tenths = (int(obedience) - 50) * 4
        obey_value = int(obedience)
    # v2.1: intimacy sealed; intimacy term removed (constant 0, field kept)。
    intimate_tenths = 0
    intimate_value = int(intimacy) if intimacy is not None else None

    if intimate and libido >= 80:
        libido_term = 15
    elif intimate and libido >= 60:
        libido_term = 10
    else:
        libido_term = 0

    if in_progress and pleasure >= 80:
        pleasure_term = 20
    elif in_progress and pleasure >= 60:
        pleasure_term = 10
    else:
        pleasure_term = 0

    tension_term = 0  # v2.1: personal tension retired; scene tension is not a willingness term

    raw_shame, compensation, shame_term = shame_parts(shame, libido)
    if fatigue >= 80:
        fatigue_term = -20
    elif fatigue >= 60:
        fatigue_term = -10
    else:
        fatigue_term = 0

    tenths = (
        int(base_attitude) * 10
        + obey_tenths
        + intimate_tenths
        + libido_term * 10
        + pleasure_term * 10
        + tension_term * 10
        + shame_term * 10
        + fatigue_term * 10
    )
    terms = {
        "base_attitude": int(base_attitude),
        "obedience_term": tenths_number(obey_tenths),
        "intimacy_term": tenths_number(intimate_tenths),
        "libido_term": libido_term,
        "pleasure_term": pleasure_term,
        "tension_term": tension_term,
        "shame_term": shame_term,
        "fatigue_term": fatigue_term,
    }
    return {
        "terms": terms,
        "willingness": tenths_number(tenths),
        "tenths": tenths,
        "passed": tenths >= PASS_TENTHS,
        "die_cap": tenths // 10,
        "inputs": {
            "obedience": obey_value,
            "intimacy": intimate_value,
            "libido": libido,
            "pleasure": pleasure,
            "tension": tension,
            "shame": shame,
            "fatigue": fatigue,
            "intimate_act": bool(intimate),
            "in_progress": bool(in_progress),
            "task_or_remedy": bool(task_or_remedy),
        },
        "shame": {
            "shame": shame,
            "band": raw_shame,
            "libido_compensation": compensation,
            "shame_term": shame_term,
        },
        "resistance_label": resistance_tag(raw_shame),
    }


def command_delay(obedience):
    """Delay tier from obedience toward the person who gave the order."""
    value = int(obedience)
    if value <= 19:
        return {"tier": "0-19", "effect": "command_ineffective", "obedience": value}
    if value <= 39:
        return {
            "tier": "20-39",
            "effect": "delay_5_15_min_or_conditional",
            "delay_min": 5,
            "delay_max": 15,
            "obedience": value,
        }
    if value <= 59:
        return {
            "tier": "40-59",
            "effect": "delay_up_to_5_min",
            "delay_max": 5,
            "obedience": value,
        }
    if value <= 79:
        return {
            "tier": "60-79",
            "effect": "delay_up_to_1_min",
            "delay_max": 1,
            "obedience": value,
        }
    return {
        "tier": "80-100",
        "effect": "no_delay",
        "delay_max": 0,
        "obedience": value,
    }


def _band(parameter, band, modifiers, tag_key=None):
    tags = []
    if tag_key is not None:
        tags.append(BAND_TAGS[(parameter, tag_key)])
    return {
        "parameter": parameter,
        "band": band,
        "modifiers": _public_modifiers(modifiers),
        "tags": tags,
    }


def _libido_band(value):
    if value >= 80:
        return _band(
            "libido",
            "80-100",
            {
                "pleasure_rate_factor": Fraction(3, 2),
                "intimate_fatigue_per_hour": 5,
                "alertness_effective": -20,
            },
            "80-100",
        )
    if value >= 60:
        return _band(
            "libido",
            "60-79",
            {
                "pleasure_rate_factor": Fraction(6, 5),
                "intimate_fatigue_per_hour": 7,
                "alertness_effective": -10,
            },
        )
    return None


def _fatigue_band(value):
    if value >= 80:
        return _band(
            "fatigue",
            "80-100",
            {"alertness_effective": -20, "pleasure_rate_factor": Fraction(1)},
            "80-100",
        )
    if value >= 60:
        return _band(
            "fatigue",
            "60-79",
            {
                "alertness_effective": -15,
                "pleasure_rate_factor": Fraction(4, 5),
            },
            "60-79",
        )
    if value >= 40:
        return _band(
            "fatigue",
            "40-59",
            {
                "alertness_effective": -10,
                "pleasure_rate_factor": Fraction(9, 10),
            },
        )
    if value >= 20:
        return _band(
            "fatigue",
            "20-39",
            {"alertness_effective": -5, "pleasure_rate_factor": Fraction(1)},
        )
    return None


def _pleasure_band(value):
    if value >= 100 or value <= 0:
        return None
    if value >= 80:
        return _band(
            "pleasure",
            "80-99",
            {"alertness_effective": -30},
            "80-99",
        )
    if value >= 60:
        return _band(
            "pleasure",
            "60-79",
            {"alertness_effective": -20},
            "60-79",
        )
    if value >= 30:
        return _band(
            "pleasure",
            "30-59",
            {"alertness_effective": -10},
            "30-59",
        )
    return _band("pleasure", "1-29", {"alertness_effective": -5})


def _tension_band(value):
    if value >= 70:
        return _band("tension", "70-100", {}, "70-100")
    if value >= 50:
        return _band(
            "tension",
            "50-69",
            {"threat_anomaly_alertness": 10},
        )
    if value >= 30:
        return _band("tension", "30-49", {}, "30-49")
    return None


def _libido_parts(value):
    """Return (pleasure factor, intimate fatigue per hour, alert delta)."""
    if value >= 80:
        return Fraction(3, 2), 5, -20
    if value >= 60:
        return Fraction(6, 5), 7, -10
    return Fraction(1), 10, 0


def _fatigue_parts(value):
    """Return (pleasure factor, alert delta)."""
    if value >= 80:
        return Fraction(1), -20
    if value >= 60:
        return Fraction(4, 5), -15
    if value >= 40:
        return Fraction(9, 10), -10
    if value >= 20:
        return Fraction(1), -5
    return Fraction(1), 0


def _pleasure_alert(value):
    if value >= 100 or value <= 0:
        return 0
    if value >= 80:
        return -30
    if value >= 60:
        return -20
    if value >= 30:
        return -10
    return -5


def effect_profile(personal):
    """Active personal bands and the standing modifiers they publish.

    `alertness_effective` is stock plus the always-on deltas (libido,
    fatigue, pleasure). It is not clamped and it is not stored.
    Threat-anomaly alertness stays beside it: it applies only when the
    anomaly is threat-related, and only on the 50–69 tension band.
    """
    personal = personal or empty_personal()
    libido_value = int(personal.get("libido") or 0)
    fatigue_value = int(personal.get("fatigue") or 0)
    pleasure_value = int(personal.get("pleasure") or 0)
    tension_value = int(personal.get("tension") or 0)
    alert_stock = int(personal.get("alertness") or 0)

    libido = _libido_band(libido_value)
    fatigue = _fatigue_band(fatigue_value)
    pleasure = _pleasure_band(pleasure_value)
    tension = _tension_band(tension_value)
    bands = [band for band in (libido, fatigue, pleasure, tension) if band]

    libido_factor, intimate_fatigue, from_libido = _libido_parts(libido_value)
    fatigue_factor, from_fatigue = _fatigue_parts(fatigue_value)
    from_pleasure = _pleasure_alert(pleasure_value)
    pleasure_factor = libido_factor * fatigue_factor
    alert_delta = 0  # v2.1: alertness sealed; radar removed
    threat = 0
    tags = []
    for band in bands:
        tags.extend(band["tags"])
    return {
        "bands": bands,
        "rollup": {
            "pleasure_rate_factor": _json_number(pleasure_factor),
            "pleasure_rate_from_libido": _json_number(libido_factor),
            "pleasure_rate_from_fatigue": _json_number(fatigue_factor),
            "intimate_fatigue_per_hour": intimate_fatigue,
            "alertness_from_libido": 0,
            "alertness_from_fatigue": 0,
            "alertness_from_pleasure": 0,
            "alertness_delta": alert_delta,
            "alertness_stock": alert_stock,
            "alertness_effective": alert_stock + alert_delta,
            "threat_anomaly_alertness": threat,
            "tags": tags,
        },
    }


def pair_bands(intimacy, suspicion):
    """Active directed intimacy and suspicion bands."""
    intimacy = int(intimacy)
    suspicion = int(suspicion)
    bands = []
    intimacy = 0  # v2.1 intimacy sealed; bands no longer published
    if intimacy >= 90:
        bands.append(
            _band(
                "intimacy",
                "90-100",
                {
                    "suspicion_gain_factor": Fraction(1, 2),
                    "betrayal_intimacy_loss_factor": 2,
                },
            )
        )
    elif intimacy >= 70:
        bands.append(
            _band(
                "intimacy",
                "70-89",
                {
                    "suspicion_gain_factor": Fraction(1, 2),
                    "betrayal_intimacy_loss_factor": 1,
                },
            )
        )
    if suspicion >= 80:
        bands.append(_band("suspicion", "80-100", {}, "80-100"))
    elif suspicion >= 60:
        bands.append(
            _band(
                "suspicion",
                "60-79",
                {"alertness_effective": 20},
                "60-79",
            )
        )
    elif suspicion >= 40:
        bands.append(
            _band(
                "suspicion",
                "40-59",
                {"alertness_effective": 15},
                "40-59",
            )
        )
    elif suspicion >= 20:
        bands.append(
            _band(
                "suspicion",
                "20-39",
                {"alertness_effective": 10},
                "20-39",
            )
        )
    else:
        bands.append(_band("suspicion", "0-19", {}, "0-19"))
    return bands


def currents_from_states(participants, personal_states, pairs_state):
    """Plain current maps for the ledger and the direction pack.

    A missing personal file or a missing key is 0. Pair cells are copied
    only when the state file has them.
    """
    personal = {}
    states = personal_states if isinstance(personal_states, dict) else {}
    for pid in participants:
        cid = str(pid)
        state = states.get(cid)
        current = state.get("current") if isinstance(state, dict) else None
        row = {}
        for name in PERSONAL_NAMES:
            value = current.get(name) if isinstance(current, dict) else None
            row[name] = value if type(value) is int else 0
        personal[cid] = row
    pairs = {}
    raw = pairs_state.get("current") if isinstance(pairs_state, dict) else None
    if isinstance(raw, dict):
        for src, targets in raw.items():
            if not isinstance(targets, dict):
                continue
            bucket = {}
            for dst, cell in targets.items():
                if not isinstance(cell, dict):
                    continue
                bucket[str(dst)] = {
                    name: cell[name] if type(cell.get(name)) is int else 0
                    for name in PAIR_NAMES
                }
            pairs[str(src)] = bucket
    return {"personal": personal, "pairs": pairs}


def pair_cell(currents, src, dst):
    if not currents:
        return None
    pairs = currents.get("pairs") if isinstance(currents, dict) else None
    if not isinstance(pairs, dict):
        return None
    targets = pairs.get(src)
    if not isinstance(targets, dict):
        return None
    cell = targets.get(dst)
    if not isinstance(cell, dict):
        return None
    return cell


def _optional_bool(obj, key, what, code):
    if key not in obj or obj[key] is None:
        return False
    value = obj[key]
    if type(value) is not bool:
        raise EngineError(code, "%s must be a boolean" % what)
    return value


def parse_willingness_request(request):
    """Shape-check a `params willingness` document. Does not read state."""
    code = "invalid_willingness"
    if not isinstance(request, dict):
        raise EngineError(code, "willingness request must be an object")
    actor = request.get("actor")
    if not isinstance(actor, str) or not actor.strip():
        raise EngineError(code, "actor is empty")
    kind = request.get("kind", "behavior")
    if kind not in ("behavior", "command"):
        raise EngineError(code, "kind must be behavior or command")
    initiator = request.get("initiator", None)
    if initiator is not None:
        if not isinstance(initiator, str) or not initiator.strip():
            raise EngineError(code, "initiator is empty")
        if initiator == actor:
            raise EngineError(code, "initiator is the actor")
    if kind == "command" and initiator is None:
        raise EngineError(code, "a command needs an initiator")
    base = require_base_attitude(request.get("base_attitude"), "base_attitude", code)
    citations = require_citations(request.get("citations"), "citations", code)
    return {
        "actor": actor,
        "initiator": initiator,
        "kind": kind,
        "base_attitude": base,
        "citations": list(citations),
        "intimate": _optional_bool(request, "intimate", "intimate", code),
        "in_progress": _optional_bool(request, "in_progress", "in_progress", code),
        "task_or_remedy": _optional_bool(
            request, "task_or_remedy", "task_or_remedy", code
        ),
        "executed": _optional_bool(request, "executed", "executed", code),
    }


def public_ledger(result, *, executed):
    """Operator-facing ledger. The tag is present only when executed."""
    tag = result["resistance_label"] if executed else None
    return {
        "terms": dict(result["terms"]),
        "willingness": result["willingness"],
        "passed": result["passed"],
        "enters_pk": not result["passed"],
        "die_cap": result["die_cap"],
        "inputs": dict(result["inputs"]),
        "shame": dict(result["shame"]),
        "executed": bool(executed),
        "resistance_label": tag,
    }
