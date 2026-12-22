"""ABC grading table (v1.87): program-owned coordinate adjudication.

The table lives at <dataset>/abc.json (cast.json pattern). Executors
declare facts (presence, light-presence count, door state, mechanism,
reachable C rung); the program computes conclusions (A class, landed
(A,B,C) coordinate, achieved coordinates, authorization scope, plan
reconciliation, booking tiers). A dataset without abc.json runs the
legacy path untouched; a present but malformed table is an error,
never a silent downgrade.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from engine import config as config_mod
from engine.errors import EngineError

CODE = "abc_table_invalid"
A_KEYS = ("A1", "A2", "A3")
CONTACT_LEVELS = ("none", "touch", "deep")
DOOR_STATES = ("locked", "unlocked", "open", "none")
# Insider seeding is content: config.seeded_insiders are insiders by
# setting; config.never_insider ids can never earn insider status
# (unconscious contact does not earn it).


def table_path(root):
    return Path(root) / "abc.json"


def insiders_path(root):
    return Path(root) / "insiders.json"


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate_table(table):
    """Structural validation; raises EngineError on any defect."""
    if not isinstance(table, dict) or not isinstance(table.get("A"), dict):
        raise EngineError(CODE, "abc.json must carry an A object")
    for a in A_KEYS:
        block = table["A"].get(a)
        if not isinstance(block, dict) or not isinstance(block.get("B"), dict):
            raise EngineError(CODE, "abc.json %s.B missing" % a)
        cells = block["B"]
        keys = sorted(int(k) for k in cells if str(k).isdigit())
        if keys != list(range(0, max(keys) + 1)) or not keys:
            raise EngineError(CODE, "abc.json %s B cells not continuous from 0" % a)
        for b in keys:
            cell = cells[str(b)]
            if not isinstance(cell, dict):
                raise EngineError(CODE, "%s-B%s not an object" % (a, b))
            if not isinstance(cell.get("name"), str) or not cell["name"].strip():
                raise EngineError(CODE, "%s-B%s name missing" % (a, b))
            if not isinstance(cell.get("class"), str) or not cell["class"].strip():
                raise EngineError(CODE, "%s-B%s class missing" % (a, b))
            rungs = cell.get("rungs")
            if not isinstance(rungs, list) or not rungs:
                raise EngineError(CODE, "%s-B%s rungs missing" % (a, b))
            if b == 0 and len(rungs) != 1:
                raise EngineError(CODE, "%s-B0 must hold only C0" % a)
            for i, rung in enumerate(rungs):
                what = "%s-B%s-C%s" % (a, b, i)
                if not isinstance(rung, dict) or rung.get("c") != i:
                    raise EngineError(CODE, "%s c not continuous" % what)
                if not isinstance(rung.get("name"), str) or not rung["name"].strip():
                    raise EngineError(CODE, "%s name missing" % what)
                if not isinstance(rung.get("criteria"), str) or not rung["criteria"].strip():
                    raise EngineError(CODE, "%s criteria missing" % what)
                tags = rung.get("tags")
                if not isinstance(tags, dict):
                    raise EngineError(CODE, "%s tags missing" % what)
                if tags.get("contact") not in CONTACT_LEVELS:
                    raise EngineError(CODE, "%s tags.contact invalid" % what)
                if not isinstance(tags.get("channels"), list):
                    raise EngineError(CODE, "%s tags.channels invalid" % what)
                if not _is_int(tags.get("min_actors")) or tags["min_actors"] < 1:
                    raise EngineError(CODE, "%s tags.min_actors invalid" % what)
                if not isinstance(tags.get("culminating"), bool):
                    raise EngineError(CODE, "%s tags.culminating invalid" % what)
                if tags.get("exposure") is not None and not isinstance(
                    tags.get("exposure"), str
                ):
                    raise EngineError(CODE, "%s tags.exposure invalid" % what)
                if bool(rung.get("top")) != (i == len(rungs) - 1):
                    raise EngineError(CODE, "%s top marker wrong" % what)
    return table


def load_table(root):
    """(table, sha256) or (None, None) when the dataset has no table."""
    path = table_path(root)
    if not path.is_file():
        return None, None
    raw = path.read_bytes()
    try:
        table = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise EngineError(CODE, "abc.json unreadable: %s" % exc)
    validate_table(table)
    return table, hashlib.sha256(raw).hexdigest()


def cell_of(table, a, b):
    try:
        return table["A"][a]["B"][str(int(b))]
    except Exception:
        return None


def rung_of(table, a, b, c):
    cell = cell_of(table, a, b)
    if cell is None or not _is_int(c):
        return None
    rungs = cell["rungs"]
    if c < 0 or c >= len(rungs):
        return None
    return rungs[c]


def top_c(table, a, b):
    cell = cell_of(table, a, b)
    return len(cell["rungs"]) - 1 if cell else None


def max_b(table, a):
    return max(int(k) for k in table["A"][a]["B"])


def load_insiders(root):
    """Insider registry list; missing file reads as the seeded set."""
    config = config_mod.load_config(root)
    never = {str(r) for r in config.get("never_insider") or []}
    path = insiders_path(root)
    if not path.is_file():
        return [str(r) for r in config.get("seeded_insiders") or []
                if str(r) not in never]
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise EngineError(CODE, "insiders.json unreadable: %s" % exc)
    rows = doc.get("insiders") if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        raise EngineError(CODE, "insiders.json must carry an insiders list")
    return [str(r) for r in rows if str(r) not in never]


def compute_a(present, light_count, door, insiders, protagonist=None):
    if protagonist is None:
        protagonist = config_mod.protagonist_id()
    """A class from one beat's presence declaration.

    Outsiders = present persons outside the segment-start insider
    registry (protagonist excluded) + light-presence count.
    0 outsiders and a locked door -> A1; total <= 10 -> A2; else A3.
    """
    insider_set = set(insiders or [])
    outsiders = 0
    for pid in present or []:
        pid = str(pid)
        if pid == protagonist:
            continue
        if pid not in insider_set:
            outsiders += 1
    outsiders += int(light_count or 0)
    if outsiders == 0 and door == "locked":
        return "A1", outsiders
    if outsiders <= 10:
        return "A2", outsiders
    return "A3", outsiders


def validate_presence(presence, participants, light_range=None, what="presence"):
    """Validate one beat presence declaration; returns normalized copy."""
    if not isinstance(presence, dict):
        raise EngineError("abc_presence_invalid", "%s must be an object" % what)
    present = presence.get("present")
    if not isinstance(present, list) or not present:
        raise EngineError(
            "abc_presence_invalid", "%s.present must be a non-empty list" % what
        )
    present = [str(p) for p in present]
    unknown = [p for p in present if participants and p not in participants]
    if unknown:
        raise EngineError(
            "abc_presence_invalid",
            "%s.present names non-participants: %s" % (what, ", ".join(unknown)),
        )
    light = presence.get("light_count")
    if not _is_int(light) or light < 0:
        raise EngineError(
            "abc_presence_invalid", "%s.light_count must be an integer >= 0" % what
        )
    door = presence.get("door")
    if door not in DOOR_STATES:
        raise EngineError(
            "abc_presence_invalid",
            "%s.door must be one of %s" % (what, ", ".join(DOOR_STATES)),
        )
    if isinstance(light_range, (list, tuple)) and len(light_range) == 2:
        lo, hi = light_range
        if _is_int(lo) and _is_int(hi) and not (lo <= light <= hi):
            fact = presence.get("basis_fact")
            if not isinstance(fact, str) or not fact.strip():
                raise EngineError(
                    "abc_presence_invalid",
                    "%s.light_count %s outside shell range [%s, %s] without "
                    "a basis_fact" % (what, light, lo, hi),
                )
    out = {"present": present, "light_count": light, "door": door}
    if isinstance(presence.get("sub_space"), str) and presence["sub_space"].strip():
        out["sub_space"] = presence["sub_space"]
    if isinstance(presence.get("basis_fact"), str) and presence["basis_fact"].strip():
        out["basis_fact"] = presence["basis_fact"]
    return out


def validate_coordinate(table, coord, what="coordinate", require_c=True):
    """Validate {a, b, c} against the table; returns normalized dict."""
    if not isinstance(coord, dict):
        raise EngineError("abc_coordinate_invalid", "%s must be an object" % what)
    a = coord.get("a")
    if a not in A_KEYS:
        raise EngineError(
            "abc_coordinate_invalid", "%s.a must be one of A1/A2/A3" % what
        )
    b = coord.get("b")
    if not _is_int(b) or cell_of(table, a, b) is None:
        raise EngineError(
            "abc_coordinate_invalid", "%s.b %r not a cell of %s" % (what, b, a)
        )
    out = {"a": a, "b": b}
    if require_c or coord.get("c") is not None:
        c = coord.get("c")
        if rung_of(table, a, b, c) is None:
            raise EngineError(
                "abc_coordinate_invalid",
                "%s.c %r outside %s-B%s ladder" % (what, c, a, b),
            )
        out["c"] = c
    return out


def coord_key(coord):
    return (coord["a"], int(coord["b"]), int(coord.get("c") or 0))


def coord_geq(table, landed, target):
    """True when landed reaches target: same A, B above, or B equal
    with C at or above. Cross-A reach is judged by class tags, not
    here."""
    if landed["a"] != target["a"]:
        return False
    if int(landed["b"]) != int(target["b"]):
        return int(landed["b"]) > int(target["b"])
    return int(landed.get("c") or 0) >= int(target.get("c") or 0)


def next_rung(table, coord):
    """The program-given next step from an achieved coordinate:
    C+1 inside the cell, else B+1 C0, else None (table exhausted)."""
    a, b, c = coord["a"], int(coord["b"]), int(coord.get("c") or 0)
    if c < top_c(table, a, b):
        return {"a": a, "b": b, "c": c + 1}
    if b < max_b(table, a):
        return {"a": a, "b": b + 1, "c": 0}
    return None


def proven_classes(table, coordinates_for_actor):
    """Behavior classes proven in any A (cross-A transfer surface)."""
    classes = []
    for a, coord in sorted((coordinates_for_actor or {}).items()):
        if not isinstance(coord, dict):
            continue
        cell = cell_of(table, a, coord.get("b"))
        if cell and int(coord.get("b") or 0) > 0 and cell["class"] not in classes:
            classes.append(cell["class"])
    return classes


def validate_direction_columns(table, direction, grains):
    """Validate direction.abc_columns + grain target coordinates.

    Columns: {A1/A2/A3: {b_ceiling, c_target, route}}. Grain targets
    (grain.abc_target {a,b,c}) must not exceed their A column's
    b_ceiling; c is a nominal goal and may pass c_target (v1.99).
    Returns the normalized columns dict.
    """
    columns = direction.get("abc_columns")
    if not isinstance(columns, dict) or not columns:
        raise EngineError(
            "abc_direction_invalid", "direction.abc_columns must be a non-empty object"
        )
    out = {}
    for a, col in columns.items():
        if a not in A_KEYS or not isinstance(col, dict):
            raise EngineError(
                "abc_direction_invalid", "abc_columns.%s invalid" % a
            )
        b = col.get("b_ceiling")
        if not _is_int(b) or cell_of(table, a, b) is None:
            raise EngineError(
                "abc_direction_invalid",
                "abc_columns.%s.b_ceiling %r not a cell" % (a, b),
            )
        c = col.get("c_target")
        if rung_of(table, a, b, c) is None:
            raise EngineError(
                "abc_direction_invalid",
                "abc_columns.%s.c_target %r outside ladder" % (a, c),
            )
        route = col.get("route")
        if not isinstance(route, str) or len(route.strip()) < 12:
            raise EngineError(
                "abc_direction_invalid",
                "abc_columns.%s.route must state the feasible route" % a,
            )
        out[a] = {"b_ceiling": b, "c_target": c, "route": route}
    for grain in grains or []:
        if not isinstance(grain, dict):
            continue
        target = grain.get("abc_target")
        if target is None:
            continue
        coord = validate_coordinate(table, target, "grain abc_target")
        col = out.get(coord["a"])
        if col is None:
            raise EngineError(
                "abc_direction_invalid",
                "grain target %s has no abc_columns entry" % coord["a"],
            )
        # v1.99: c_target is the direction's goal rung, not a cap —
        # paving may pass it up to the cell top (validate_coordinate
        # already bounds c inside the ladder). Only b is capped.
        if coord["b"] > col["b_ceiling"]:
            raise EngineError(
                "abc_direction_invalid",
                "grain target %s exceeds its A column ceiling" % coord,
            )
    return out


def booking_tiers(table, landed_coords, complete_fact_actors):
    """Derive coerced_* tiers per actor from landed coordinates.

    Touch tier from any contact>=touch rung, deep tier from
    contact=deep, complete tier when a landed rung carries the
    culminating tag AND a culmination close fact names the actor.
    Highest tier only per actor per segment: tiers never stack
    (touch +1 / deep +3 / complete +5 at settlement).
    """
    out = {}
    for actor, coords in (landed_coords or {}).items():
        tiers = []
        contact_rank = 0
        free = False
        for coord in coords or []:
            rung = rung_of(table, coord["a"], coord["b"], coord.get("c"))
            if rung is None:
                continue
            rank = CONTACT_LEVELS.index(rung["tags"]["contact"])
            contact_rank = max(contact_rank, rank)
            if rung["tags"].get("culminating"):
                free = True
        if free and actor in (complete_fact_actors or set()):
            tiers.append("coerced_complete")
        elif contact_rank >= 2:
            tiers.append("coerced_deep")
        elif contact_rank >= 1:
            tiers.append("coerced_touch")
        if tiers:
            out[actor] = tiers
    return out


def shame_act_for(table, coord):
    """Shame behavior item derived from a landed coordinate's tags.

    Exposure labels are pack vocabulary: config.exposure_acts maps a
    rung's exposure label to a shame act. Without a mapping, the act
    derives from contact degree only.
    """
    rung = rung_of(table, coord["a"], coord["b"], coord.get("c"))
    if rung is None:
        return None
    tags = rung["tags"]
    exposure = tags.get("exposure")
    if exposure:
        mapped = (config_mod.current().get("exposure_acts") or {}).get(exposure)
        if mapped:
            return str(mapped)
        return "exposure"
    if tags["contact"] == "deep":
        return "contact_close"
    if tags["contact"] == "touch":
        # Direct-contact cells sit at B3+ in the reference shape;
        # clothed touch below that.
        return "contact_direct" if int(coord["b"]) >= 3 else "contact_clothed"
    return None
