"""Presence bound to ignition.

Encounter pools (config.encounter_pools): presence is bound to
ignition. A candidate appears only when the pool ignited and the
dice put them in the actor set (or a user_task names/dices them).
Not ignited, or ignited but not diced: absent by default, with no
presence filing, intent, derivation, or closing state. Structural
roles are filled by a light-presence substitute declared at open
(basis.substitute). Pools in config.notice_exempt_pools stamp
absence like the rest but emit no absence_notice, where a notice
would leak an unperceived candidate.

Structural pools (config.structural_pools): the candidate role
constitutes the scene, so presence is decoupled from ignition.

At seed screen the engine stamps basis.absent_candidates and
basis.absence_notice, the single objective fact line for the
protagonist cabin. Absence is not booked: it is not the candidate
decision and leaves no reflection material. A segment without the
stamp predates the mechanism (or hangs no encounter pool) and is
never judged retroactively.
"""

from __future__ import annotations

import re

from engine import config as config_mod
from engine import ignition as ignition_mod
from engine.errors import EngineError
from engine.store import read_json_optional

def encounter_pools():
    return tuple(str(p) for p in config_mod.current().get("encounter_pools") or [])


def notice_exempt_pools():
    return tuple(str(p) for p in config_mod.current().get("notice_exempt_pools") or [])


def structural_pools():
    return tuple(str(p) for p in config_mod.current().get("structural_pools") or [])


# Step text may state the objective absence fact itself; a name
# inside an absence clause is that statement, not a presence claim.
_ABSENCE_MARKERS = (
    "not present", "absent", "did not arrive", "not attending",
    "no-show", "missing",
)


def hung_encounter_pools(segment):
    basis = segment.get("basis") if isinstance(segment, dict) else None
    wanted = (basis or {}).get("seed_pools") or []
    return [str(p) for p in wanted if str(p) in encounter_pools()]


def pool_candidates(seeds_doc, pool_ids, seat_candidates=None):
    """Candidate ids of the given pools, in row order, deduped.

    Every entry row counts (encounter rows included); pre-listed
    candidate seats join when an encounter pool is hung.
    """
    index = ignition_mod.pool_index(seeds_doc or {})
    out = []
    for pool_id in pool_ids or []:
        pool = index.get(str(pool_id)) or {}
        for entry in pool.get("entries") or []:
            for row in ignition_mod.entry_rows(entry):
                actor = str(row["actor"])
                if actor not in out:
                    out.append(actor)
    if pool_ids:
        for seat in seat_candidates or []:
            seat = str(seat)
            if seat not in out:
                out.append(seat)
    return out


def absent_candidates(segment):
    """Stamped absent list, or None when the segment is unarmed."""
    basis = segment.get("basis") if isinstance(segment, dict) else None
    if not isinstance(basis, dict):
        return None
    raw = basis.get("absent_candidates")
    if not isinstance(raw, list):
        return None
    return [str(x) for x in raw]


def character_name(paths, character_id):
    """Display name from the character file's profile head line."""
    doc = read_json_optional(paths.character(str(character_id))) or {}
    profile = doc.get("profile") or {}
    text = profile.get("profile_text") or ""
    head = text.split("\n", 1)[0].strip()
    name = re.split(r"[|]", head, maxsplit=1)[0].strip()
    if name and not re.fullmatch(r"[A-Za-z0-9_]+", name):
        return name
    return str(character_id)


def absence_notice(paths, absent, substitute_role=None):
    """The one objective fact line for the protagonist's cabin, or None."""
    if not absent:
        return None
    names = ", ".join(character_name(paths, cid) for cid in absent)
    notice = "%s is not present." % names
    if substitute_role:
        notice += " %s stands in." % str(substitute_role).strip().rstrip(".")
    return notice


def validate_substitute(paths, segment, seeds_doc):
    """Validate basis.substitute at open; return its role or None.

    Shape: {role: str, seat_id?: str} — a light-presence stand-in
    described by role only. The substitute may not be a candidate
    themselves (id or name), may not name a filed participant as its
    seat, and only makes sense on an encounter-pool segment.
    """
    basis = segment.get("basis") if isinstance(segment, dict) else None
    sub = (basis or {}).get("substitute")
    if sub is None:
        return None
    pools = hung_encounter_pools(segment)
    if not pools:
        raise EngineError(
            "invalid_substitute",
            "basis.substitute declared but no encounter pool is hung "
            "(%s); a stand-in only fills a structural role left by "
            "absent candidates" % "/".join(encounter_pools()),
        )
    if not isinstance(sub, dict):
        raise EngineError(
            "invalid_substitute",
            "basis.substitute must be an object {role, seat_id?}",
        )
    role = sub.get("role")
    if not isinstance(role, str) or not role.strip():
        raise EngineError(
            "invalid_substitute", "basis.substitute.role must name the "
            "stand-in's role"
        )
    role = role.strip()
    candidates = pool_candidates(
        seeds_doc, pools, (basis or {}).get("candidate_seats")
    )
    for cid in candidates:
        if cid in role or character_name(paths, cid) in role:
            raise EngineError(
                "invalid_substitute",
                "basis.substitute role %r names candidate %s; the "
                "stand-in is a light presence, never the candidate "
                "himself" % (role, cid),
            )
    seat_id = sub.get("seat_id")
    if seat_id is not None:
        participants = [str(p) for p in segment.get("participants") or []]
        if str(seat_id) in candidates or str(seat_id) in participants:
            raise EngineError(
                "invalid_substitute",
                "basis.substitute.seat_id %s is a filed participant / "
                "candidate; the stand-in seat is a light presence"
                % seat_id,
            )
    return role


def stamp_absence(paths, segment, seeds_doc):
    """Stamp absent_candidates + absence_notice at seed screen.

    Returns the absent list, or None when no encounter pool is hung
    (structural / pool-less segments stay unarmed). The actor set is
    the fired ignition actors plus user_task actors; everyone else
    among the encounter candidates is absent — encounter-die hits
    included when the pool did not ignite.
    """
    pools = hung_encounter_pools(segment)
    if not pools:
        return None
    basis = segment.setdefault("basis", {})
    candidates = pool_candidates(
        seeds_doc, pools, basis.get("candidate_seats")
    )
    present = set(ignition_mod.escalated_actor_set(segment))
    present.update(ignition_mod.task_actors(segment))
    absent = [cid for cid in candidates if cid not in present]
    basis["absent_candidates"] = absent
    sub = basis.get("substitute")
    role = sub.get("role") if isinstance(sub, dict) else None
    if any(p in notice_exempt_pools() for p in pools):
        basis["absence_notice"] = None
    else:
        basis["absence_notice"] = absence_notice(paths, absent, role)
    return absent


def _violation(segment, who, where):
    raise EngineError(
        "candidate_absent_violation",
        "segment %s: %s is an undiced encounter-pool candidate and "
        "absent by default (v1.98 presence bound to ignition); %s "
        "may not carry the actor as present"
        % (segment.get("segment_id"), who, where),
    )


def enforce_not_absent(segment, character_id, where):
    absent = absent_candidates(segment)
    if absent and str(character_id) in absent:
        _violation(segment, str(character_id), where)


def enforce_present_list(segment, present, where):
    absent = absent_candidates(segment)
    if not absent:
        return
    for pid in present or []:
        if str(pid) in absent:
            _violation(segment, str(pid), where)


def enforce_step_text(paths, segment, steps):
    """Steps may not present an absent candidate as on scene.

    Structured present/participants fields are judged directly; in
    free text, the candidate's id never belongs, and the actor's name may
    appear only inside an absence statement (the objective fact).
    """
    absent = absent_candidates(segment)
    if not absent:
        return
    names = {cid: character_name(paths, cid) for cid in absent}
    for i, step in enumerate(steps or []):
        if not isinstance(step, dict):
            continue
        for field in ("present", "participants", "present_ids"):
            value = step.get(field)
            if isinstance(value, list):
                enforce_present_list(
                    segment, value, "steps[%s].%s" % (i, field)
                )
        for field in ("action", "outcome"):
            text = step.get(field)
            if not isinstance(text, str):
                continue
            for cid, name in names.items():
                for clause in re.split(r"[。；;！？\n]", text):
                    if (cid in clause or name in clause) and not any(
                        marker in clause for marker in _ABSENCE_MARKERS
                    ):
                        _violation(
                            segment, cid, "steps[%s].%s" % (i, field)
                        )
