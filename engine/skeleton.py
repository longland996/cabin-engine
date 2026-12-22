"""Perceived skeleton -> deterministic prose memory.

The generator declares a structured perceived skeleton at segment
close (escalated segments mandatory); the engine renders it into
prose by template. The skeleton is what the protagonist perceived,
grain by grain: who (real name only when known), where relative to
the protagonist, what was done in body language, clothing
disposition, the protagonist reaction, and the outcome. No
coordinates, no direction, no others' intent. The rendered prose
is the protagonist memory substrate and is archived with the
segment, never compressed away.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from engine import config as config_mod
from engine.errors import EngineError

COORD_RE = re.compile(
    r"A[123]\s*B\d|B\d\s*C\d|\b[ABC]\d\b|coordinate|ceiling rung|next rung|"
    r"c_target|b_ceiling|landed|multi_escalated|multi_daily"
)
def skeleton_words(kind):
    words = (config_mod.current().get("skeleton_words") or {}).get(kind) or []
    return tuple(str(w) for w in words)


def character_names(root):
    """id -> display name (explicit name field, else profile head)."""
    names = {}
    chars = Path(root) / "characters"
    if chars.is_dir():
        for path in sorted(chars.glob("*.json")):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            profile = doc.get("profile") or {}
            name = None
            if isinstance(profile, dict):
                name = profile.get("name") or profile.get("display_name")
            if not name:
                text = profile.get("profile_text") or profile.get("core") or "" if isinstance(profile, dict) else ""
                head = re.split(r"[|\n]", str(text), 1)[0].strip()
                if head and len(head) <= 40:
                    name = head
            if name:
                names[path.stem] = str(name).strip()
    return names


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _scan_coords(value, what):
    if isinstance(value, str) and COORD_RE.search(value):
        raise EngineError(
            "skeleton_coordinate_leak",
            "%s carries coordinate/director language: %r" % (what, value[:40]),
        )
    if isinstance(value, list):
        for item in value:
            _scan_coords(item, what)
    if isinstance(value, dict):
        for item in value.values():
            _scan_coords(item, what)


def validate_skeleton(skeleton, current, beats, names, *, required):
    """Validate a perceived skeleton declaration. Returns it or None."""
    if skeleton is None:
        if required:
            raise EngineError(
                "skeleton_missing",
                "escalated segment %s closing must declare perceived_skeleton"
                % current.get("segment_id"),
            )
        return None
    if not isinstance(skeleton, dict):
        raise EngineError("skeleton_invalid", "perceived_skeleton must be an object")
    grains = skeleton.get("grains")
    if not isinstance(grains, list) or not grains:
        raise EngineError(
            "skeleton_invalid", "perceived_skeleton.grains must be a non-empty list"
        )
    _scan_coords(skeleton, "perceived_skeleton")
    real_names = set(names.values())
    presence_by_grain = {}
    landed_by_grain = {}
    for beat in beats or []:
        if isinstance(beat, dict) and isinstance(beat.get("grain"), int):
            presence_by_grain[beat["grain"]] = (
                (beat.get("presence") or {}).get("present") or []
            )
            landed_by_grain[beat["grain"]] = beat.get("landed") or []
    participants = [str(p) for p in current.get("participants") or []]
    for i, grain in enumerate(grains):
        what = "perceived_skeleton.grains[%d]" % i
        if not isinstance(grain, dict):
            raise EngineError("skeleton_invalid", "%s must be an object" % what)
        for key in ("time", "protagonist"):
            if not _text(grain.get(key)):
                raise EngineError(
                    "skeleton_invalid", "%s.%s must be non-empty text" % (what, key)
                )
        present_ids = presence_by_grain.get(i + 1, participants)
        present_names = {names.get(pid) for pid in present_ids}
        landed_b = [
            row.get("b") for row in landed_by_grain.get(i + 1, [])
            if isinstance(row, dict) and isinstance(row.get("b"), int)
        ]
        max_b = max(landed_b) if landed_b else None
        actors = grain.get("actors") or []
        if not isinstance(actors, list):
            raise EngineError("skeleton_invalid", "%s.actors must be a list" % what)
        for j, actor in enumerate(actors):
            awhat = "%s.actors[%d]" % (what, j)
            if not isinstance(actor, dict) or not _text(actor.get("who")):
                raise EngineError(
                    "skeleton_invalid", "%s.who must be non-empty text" % awhat
                )
            who = actor["who"].strip()
            known = actor.get("known")
            if not isinstance(known, bool):
                raise EngineError(
                    "skeleton_invalid", "%s.known must be boolean" % awhat
                )
            if known and who not in present_names:
                raise EngineError(
                    "skeleton_unknown_name",
                    "%s: known person %r is not in this grain's presence"
                    % (awhat, who),
                )
            if not known and who in real_names:
                raise EngineError(
                    "skeleton_unknown_name",
                    "%s: unknown person must use an unnamed referent, "
                    "not the real name %r" % (awhat, who),
                )
            acts = actor.get("acts") or []
            if not isinstance(acts, list) or not all(_text(a) for a in acts):
                raise EngineError(
                    "skeleton_invalid", "%s.acts must be a list of text" % awhat
                )
            joined = ", ".join(acts)
            if max_b is not None:
                if max_b <= 2 and any(w in joined for w in skeleton_words("deep") + skeleton_words("direct")):
                    raise EngineError(
                        "skeleton_channel_mismatch",
                        "%s acts claim deep/direct contact but the "
                        "grain's landed degree is shallow" % awhat,
                    )
                if max_b >= 5 and acts and all(
                    any(w in a for w in skeleton_words("idle")) for a in acts
                ):
                    raise EngineError(
                        "skeleton_channel_mismatch",
                        "%s acts claim no contact but the grain landed deep"
                        % awhat,
                    )
        reaction = grain.get("protagonist_reaction") or []
        if not isinstance(reaction, list) or not all(_text(r) for r in reaction):
            raise EngineError(
                "skeleton_invalid", "%s.protagonist_reaction must be a list of text" % what
            )
    return skeleton


def render_skeleton(skeleton, *, date_label="", scene=""):
    """Deterministic template rendering; same skeleton, same prose."""
    head = skeleton.get("date") or date_label
    place = skeleton.get("scene") or scene
    lines = []
    if head or place:
        lines.append(", ".join(x for x in (head, place) if x) + ".")
    for grain in skeleton.get("grains") or []:
        parts = ["%s, %s." % (grain.get("time", ""), grain.get("protagonist", ""))]
        for actor in grain.get("actors") or []:
            acts = ", ".join(actor.get("acts") or [])
            pos = actor.get("pos") or ""
            sentence = actor.get("who", "")
            if pos:
                sentence += " at " + pos
            if acts:
                sentence += (", " if pos else "") + acts
            if actor.get("clothing"):
                sentence += " (%s)" % actor["clothing"]
            parts.append(sentence + ".")
        reaction = grain.get("protagonist_reaction") or []
        if reaction:
            parts.append("Reaction: " + ", ".join(reaction) + ".")
        if grain.get("outcome"):
            parts.append(str(grain["outcome"]) + ".")
        lines.append("".join(parts))
    return "\n".join(lines)


def apply_digest_prose(digest, prose):
    """Digest escalated portion carries the rendered prose verbatim."""
    if not prose:
        return digest
    if digest and prose in digest:
        return digest
    if digest:
        return digest.rstrip() + "\n" + prose
    return prose


def recent_perceived_prose(root, limit=3):
    """Latest settled segments' rendered prose, newest last."""
    archive = Path(root) / "archive"
    rows = []
    if archive.is_dir():
        for path in archive.glob("segment_*.json"):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            prose = doc.get("perceived_prose")
            if _text(prose):
                rows.append((str(doc.get("end") or ""), doc.get("segment_id"), prose))
    rows.sort()
    return [
        {"segment_id": seg, "prose": prose} for _end, seg, prose in rows[-limit:]
    ]
