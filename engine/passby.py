"""Program-drawn pass-by roll.

The Passby pass-by judgment sits between segments — after one segment
settles, before the next is generated — so the `roll` command, which
records into an open segment's basis, cannot serve it. An executor-rolled random number, which is neither
reproducible nor auditable. The roll is deterministic, in the same
hash family as the cast draw and the program PK dice:
SHA-256(after-segment id + boundary) mapped to [0, 1).

The threshold is the ignition formula
p = 0.2 + 0.3 * libido / 100 read from the protagonist's params stock (the
per-pool probability is abolished). The record carries p and libido alongside
roll/threshold/hit so verify can recompute the threshold from the
recorded libido, not from whatever the stock says later.

Pure computation, like `cast draw`: the operator records the full
return into the next segment shell's basis.passby (the deep_landed
pass-by segment when it hits, the originally-next segment when it
misses), and verify recomputes it (`passby_roll_mismatch`). Segments
without a basis.passby record predate the program roll and are
skipped. Records without a libido field predate the libido threshold: their roll
is still recomputed, but the threshold/hit reconciliation is
skipped (the old per-pool probability no longer exists to check
against).
"""

from __future__ import annotations

import hashlib

from engine.errors import EngineError
from engine.ignition import ignition_probability, read_libido

Passby_VERSION = "cabin-passby-v1"
BOUNDARIES = ("depart", "arrive")


def passby_roll_value(after_segment, boundary):
    """One deterministic pass-by roll in [0, 1)."""
    seed = "|".join([Passby_VERSION, str(after_segment), str(boundary)])
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / float(1 << 64)


def draw_passby(paths, after_segment, boundary, libido=None):
    """Judge one pass-by boundary. Pure; writes nothing.

    `libido` defaults to the protagonist's current params stock; verify
    passes the recorded libido to recompute a stored record.
    """
    if boundary not in BOUNDARIES:
        raise EngineError(
            "usage", "passby boundary must be depart or arrive, got %s" % boundary
        )
    if libido is None:
        libido = read_libido(paths)
    p = ignition_probability(libido)
    roll = passby_roll_value(after_segment, boundary)
    return {
        "after_segment": str(after_segment),
        "boundary": str(boundary),
        "roll": roll,
        "threshold": p,
        "p": p,
        "libido": libido if isinstance(libido, int) else 0,
        "hit": roll < p,
    }


def run_passby_roll(datadir, after_segment, boundary):
    from engine.store import Paths

    paths = Paths(datadir)
    result = draw_passby(paths, after_segment, boundary)
    return result, {}, None


def passby_findings_for_segment(paths, segment):
    """Recompute one segment's recorded Passby roll and reconcile.

    Only segments whose basis carries a passby record are judged.
    Legacy records (no libido field) reconcile the roll only.
    """
    if not isinstance(segment, dict):
        return []
    basis = segment.get("basis")
    if not isinstance(basis, dict):
        return []
    recorded = basis.get("passby")
    if not isinstance(recorded, dict):
        return []
    after = recorded.get("after_segment")
    boundary = recorded.get("boundary")
    if not after or boundary not in BOUNDARIES:
        return []
    problems = []
    roll = passby_roll_value(after, boundary)
    if recorded.get("roll") != roll:
        problems.append(
            "roll recorded %r, recomputed %r" % (recorded.get("roll"), roll)
        )
    if "libido" in recorded:
        expected = draw_passby(paths, after, boundary, libido=recorded.get("libido"))
        for field in ("p", "threshold"):
            # Canonicalize float representation before comparing:
            # the record is transcribed into the segment shell, so
            # 0.236 and 0.23600000000000002 are the same threshold.
            recorded_value = recorded.get(field)
            if isinstance(recorded_value, (int, float)):
                recorded_value = round(float(recorded_value), 6)
            if recorded.get(field) is not None and recorded_value != round(
                float(expected[field]), 6
            ):
                problems.append(
                    "%s recorded %r, recomputed %r from libido %r"
                    % (field, recorded.get(field), expected[field], recorded.get("libido"))
                )
        if bool(recorded.get("hit")) != expected["hit"]:
            problems.append(
                "hit recorded %r, recomputed %r"
                % (recorded.get("hit"), expected["hit"])
            )
    if not problems:
        return []
    return [
        {
            "kind": "passby_roll_mismatch",
            "segment_id": segment.get("segment_id"),
            "detail": "segment %s passby roll mismatch: %s"
            % (segment.get("segment_id"), "; ".join(problems)),
        }
    ]
