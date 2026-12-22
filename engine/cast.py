"""Program-drawn cast presence.

Encounter-pool candidates (config.encounter_pools) are present
only when diced in by ignition. Structural scenes keep a
daily-presence draw: before a segment shell is written, the
operator calls `cast draw` and the engine draws each candidate
presence deterministically (SHA-256 of segment id + scene +
character id). The executor cannot choose or alter the result:
the draw record is stored in basis.cast_draw and verify
recomputes every roll and reconciles the roster against it
(`cast_draw_mismatch`).

Never drawn: the protagonist, structural presences whose presence
follows the scene, seat characters decided by seed-pool ignition,
and anyone a hard input names as required (those go through
--force, recorded as forced with the reason kept in the shell).
"""

from __future__ import annotations

import hashlib

from engine.errors import EngineError
from engine.store import read_json

CAST_DRAW_VERSION = "cabin-cast-v1"


def cast_roll(segment_id, scene, character_id):
    """One deterministic presence roll in [0, 1)."""
    seed = "|".join(
        [CAST_DRAW_VERSION, str(segment_id), str(scene), str(character_id)]
    )
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / float(1 << 64)


def load_cast_config(paths):
    doc = read_json(paths.cast) if paths.cast.is_file() else None
    if not isinstance(doc, dict) or not isinstance(doc.get("scenes"), dict):
        raise EngineError(
            "invalid_cast_config",
            "cast.json is missing or carries no scenes table",
        )
    return doc


def draw_cast(paths, segment_id, scene, forced=()):
    """Draw one scene's cast for one segment. Pure; writes nothing."""
    config = load_cast_config(paths)
    scenes = config["scenes"]
    if scene not in scenes:
        raise EngineError(
            "invalid_cast_config", "cast.json has no scene %s" % scene
        )
    spec = scenes[scene] or {}
    members = spec.get("members") or {}
    forced = [str(f) for f in (forced or [])]
    results = []
    drawn_any = False
    for cid, prob in members.items():
        cid = str(cid)
        roll = cast_roll(segment_id, scene, cid)
        is_forced = cid in forced
        drawn = is_forced or roll < float(prob)
        drawn_any = drawn_any or drawn
        results.append(
            {
                "id": cid,
                "roll": roll,
                "probability": float(prob),
                "drawn": drawn,
                "forced": is_forced,
            }
        )
    for cid in forced:
        if cid not in {row["id"] for row in results}:
            results.append(
                {
                    "id": cid,
                    "roll": None,
                    "probability": None,
                    "drawn": True,
                    "forced": True,
                }
            )
            drawn_any = True
    fallback = spec.get("fallback")
    fallback_triggered = False
    if fallback and not drawn_any:
        fallback = str(fallback)
        for row in results:
            if row["id"] == fallback:
                row["drawn"] = True
                row["fallback"] = True
        fallback_triggered = True
    return {
        "segment_id": str(segment_id),
        "scene": str(scene),
        "results": results,
        "forced": forced,
        "fallback_triggered": fallback_triggered,
    }


def run_cast_draw(datadir, segment_id, scene, forced=()):
    from engine.store import Paths

    paths = Paths(datadir)
    result = draw_cast(paths, segment_id, scene, forced)
    return result, {}, None


def _ignition_candidate_seats(paths, segment):
    """Actors pre-listed as ignition candidate seats for this segment.

    Every candidate of the hung pool is dice-eligible and
    pre-listed on the roster as a seat, whether or not the cast
    draw drew them for daily presence. Such seats are
    exempt from the cast roster reconciliation; everyone else in the
    scene table is still judged strictly.
    """
    basis = segment.get("basis") if isinstance(segment, dict) else None
    if not isinstance(basis, dict):
        return set()
    seats = {str(s) for s in (basis.get("candidate_seats") or [])}
    pool_ids = {str(p) for p in (basis.get("seed_pools") or [])}
    if pool_ids and paths.seeds.is_file():
        try:
            doc = read_json(paths.seeds)
        except Exception:
            doc = None
        for pool in (doc or {}).get("pools") or []:
            if not isinstance(pool, dict):
                continue
            if str(pool.get("pool_id") or pool.get("id")) not in pool_ids:
                continue
            for entry in pool.get("entries") or []:
                abc = (entry or {}).get("abc") if isinstance(entry, dict) else None
                for row in (abc or {}).get("rows") or []:
                    if isinstance(row, dict) and row.get("actor"):
                        seats.add(str(row["actor"]))
    return seats


def cast_draw_findings_for_segment(paths, segment):
    """Recompute one segment's recorded cast draw and reconcile.

    Only segments whose basis carries a cast_draw record are judged;
    a segment without one predates the draw (or its scene has no
    draw) and is skipped. The roster must equal drawn + forced +
    structural members: anyone in the scene's candidate table who was
    not drawn may not be rostered, and everyone drawn or forced must
    be rostered. Roster members outside the candidate table are
    structural and unconstrained. Ignition candidate seats of the
    hung pool (v1.91) are exempt: pre-listing them is required even
    when the cast draw did not draw them.
    """
    if not isinstance(segment, dict):
        return []
    basis = segment.get("basis")
    if not isinstance(basis, dict):
        return []
    recorded = basis.get("cast_draw")
    if not isinstance(recorded, dict):
        return []
    seg_id = str(segment.get("segment_id") or recorded.get("segment_id") or "")
    scene = recorded.get("scene")
    if not scene:
        return []
    try:
        config = load_cast_config(paths)
    except EngineError:
        return []
    if str(scene) not in config["scenes"]:
        # Retired scene (v1.98): the recorded draw is stock fact
        # under the old caliber; never re-judged.
        return []
    spec = (config["scenes"].get(str(scene)) or {})
    members = {str(k) for k in (spec.get("members") or {})}
    forced = [str(f) for f in (recorded.get("forced") or [])]
    expected = draw_cast(paths, seg_id, str(scene), forced)
    problems = []
    recorded_rows = {
        str(row.get("id")): row
        for row in (recorded.get("results") or [])
        if isinstance(row, dict)
    }
    expected_rows = {row["id"]: row for row in expected["results"]}
    for cid in sorted(set(recorded_rows) | set(expected_rows)):
        rec = recorded_rows.get(cid)
        exp = expected_rows.get(cid)
        if rec is None or exp is None:
            problems.append("%s: recorded/expected row missing" % cid)
            continue
        if bool(rec.get("drawn")) != bool(exp.get("drawn")):
            problems.append(
                "%s: recorded drawn=%s, recomputed %s"
                % (cid, rec.get("drawn"), exp.get("drawn"))
            )
        if exp.get("roll") is not None and rec.get("roll") is not None:
            if abs(float(rec["roll"]) - float(exp["roll"])) > 1e-9:
                problems.append("%s: roll differs from recomputation" % cid)
    participants = {str(p) for p in (segment.get("participants") or [])}
    seats = _ignition_candidate_seats(paths, segment)
    for cid, row in expected_rows.items():
        if row["drawn"] and cid not in participants:
            problems.append("%s drawn/forced but not rostered" % cid)
        if (
            not row["drawn"]
            and cid in participants
            and cid in members
            and cid not in seats
        ):
            problems.append("%s rostered but not drawn" % cid)
    if not problems:
        return []
    return [
        {
            "kind": "cast_draw_mismatch",
            "segment": seg_id,
            "detail": "segment %s cast draw does not reconcile: %s"
            % (seg_id, "; ".join(problems)),
        }
    ]
