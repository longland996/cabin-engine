"""Achieved tracks beside the ABC coordinates: axis S + axis Z.

Two independent ratcheting tracks whose shape is entirely pack data
(<dataset>/axis_s.json and <dataset>/axis_z.json, the abc.json
pattern): rung count, labels, tags, wake probabilities, and stage
gates come from the pack; the engine knows only the mechanism.

- Axis S mixes tool rungs with non-tool rungs. Landings above the
  table's a2_max_rung need an A1 column. Configured actors'
  tool rungs are stage-gated by protagonist->actor obedience
  (config.stage_gated_actors); non-tool rungs carry no gate.
  Exclusive rungs (tags.compat.exclusive, with
  tags.compat.allows_deep_contact false) are incompatible with a
  same-beat deep contact.
- Axis Z is the dormant track. Every landing rolls a program wake
  die (deterministic SHA-256 of segment + grain + rung) against the
  rung's wake_probability from axis_z.json. A hit wakes the
  protagonist at that beat: the waking beat's Z landing does not
  ratchet the track, later beats run under awake rules, shame books
  nothing for unperceived landings, and no insider conversion is
  earned from them.

A dataset without a table runs the legacy path for that axis; a
present but malformed table is an error, never a silent downgrade.
Direction ceilings are declared per actor (direction.s_ceiling /
direction.z_ceiling); a ceiling may not exceed achieved rung + 1.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from engine import abc as abc_mod
from engine import config as config_mod
from engine.errors import EngineError

AXIS_S_CODE = "axis_s_table_invalid"
AXIS_Z_CODE = "axis_z_table_invalid"
WAKE_VERSION = "cabin-axis-z-wake-v1"
# Track shape is pack data: rung count, labels, wake probabilities,
# exclusivity, and stage gates all come from axis_s.json /
# axis_z.json / config.stage_gated_actors. The engine knows only the
# mechanism: ratcheting achieved rungs, an A2 cap read from the
# table, per-beat wake dice on axis Z, and obedience stage gates on
# tool rungs for configured actors.


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def parse_rung(value, prefix, maximum, what="rung", allow_zero=False):
    """Normalize 'S5' / 5 / {'rung': 'S5'} to the integer rung."""
    if isinstance(value, dict):
        value = value.get("rung")
    if _is_int(value):
        number = value
    elif isinstance(value, str):
        text = value.strip().upper()
        if text.startswith(prefix):
            text = text[len(prefix):]
        if not text.isdigit():
            raise EngineError(
                "axis_rung_invalid",
                "%s %r is not a %s rung" % (what, value, prefix),
            )
        number = int(text)
    else:
        raise EngineError(
            "axis_rung_invalid",
            "%s %r is not a %s rung" % (what, value, prefix),
        )
    low = 0 if allow_zero else 1
    if number < low or number > maximum:
        raise EngineError(
            "axis_rung_invalid",
            "%s %s%s outside %s%s-%s%s"
            % (what, prefix, number, prefix, low, prefix, maximum),
        )
    return number


def rung_name(prefix, number):
    return "%s%s" % (prefix, number)


def _load_table(root, filename, code, validate):
    path = Path(root) / filename
    if not path.is_file():
        return None, None
    raw = path.read_bytes()
    try:
        table = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise EngineError(code, "%s unreadable: %s" % (filename, exc))
    validate(table)
    return table, hashlib.sha256(raw).hexdigest()


def validate_axis_s_table(table):
    if not isinstance(table, dict) or not isinstance(table.get("rungs"), list):
        raise EngineError(AXIS_S_CODE, "axis_s.json must carry a rungs list")
    a2_max = table.get("a2_max_rung")
    if a2_max is not None:
        parse_rung(a2_max, "S", len(table["rungs"]), "a2_max_rung")
    gates = table.get("stage_gates")
    if gates is not None and not isinstance(gates, dict):
        raise EngineError(AXIS_S_CODE, "axis_s.json stage_gates must be an object")
    rungs = table["rungs"]
    if not rungs:
        raise EngineError(AXIS_S_CODE, "axis_s.json rungs must be non-empty")
    for i, rung in enumerate(rungs, start=1):
        what = "S%s" % i
        if not isinstance(rung, dict) or rung.get("rung") != what:
            raise EngineError(AXIS_S_CODE, "axis_s.json rung %s missing/misordered" % what)
        if not isinstance(rung.get("name"), str) or not rung["name"].strip():
            raise EngineError(AXIS_S_CODE, "%s name missing" % what)
        tags = rung.get("tags")
        if not isinstance(tags, dict):
            raise EngineError(AXIS_S_CODE, "%s tags missing" % what)
        for key in ("tool", "site", "channel", "compat"):
            if key not in tags:
                raise EngineError(AXIS_S_CODE, "%s tags.%s missing" % (what, key))
        compat = tags["compat"]
        if not isinstance(compat, dict) or not isinstance(
            compat.get("allows_deep_contact"), bool
        ) or not isinstance(compat.get("exclusive"), bool):
            raise EngineError(AXIS_S_CODE, "%s tags.compat malformed" % what)
        if compat["exclusive"] and compat["allows_deep_contact"]:
            raise EngineError(
                AXIS_S_CODE,
                "%s exclusive rung cannot allow same-beat deep contact" % what,
            )
    return table


def validate_axis_z_table(table):
    if not isinstance(table, dict) or not isinstance(table.get("rungs"), list):
        raise EngineError(AXIS_Z_CODE, "axis_z.json must carry a rungs list")
    rungs = table["rungs"]
    if not rungs:
        raise EngineError(AXIS_Z_CODE, "axis_z.json rungs must be non-empty")
    previous = 0.0
    for i, rung in enumerate(rungs, start=1):
        what = "Z%s" % i
        if not isinstance(rung, dict) or rung.get("rung") != what:
            raise EngineError(
                AXIS_Z_CODE, "axis_z.json rung %s missing/misordered" % what
            )
        if not isinstance(rung.get("name"), str) or not rung["name"].strip():
            raise EngineError(AXIS_Z_CODE, "%s name missing" % what)
        prob = rung.get("wake_probability")
        if (
            not isinstance(prob, (int, float))
            or isinstance(prob, bool)
            or prob < 0
            or prob > 1
        ):
            raise EngineError(AXIS_Z_CODE, "%s wake_probability invalid" % what)
        if prob < previous:
            raise EngineError(
                AXIS_Z_CODE, "%s wake_probability below the previous rung" % what
            )
        previous = float(prob)
    if float(rungs[0]["wake_probability"]) != 0.0:
        raise EngineError(AXIS_Z_CODE, "Z1 wake_probability must be 0")
    return table


def load_axis_s_table(root):
    return _load_table(root, "axis_s.json", AXIS_S_CODE, validate_axis_s_table)


def load_axis_z_table(root):
    return _load_table(root, "axis_z.json", AXIS_Z_CODE, validate_axis_z_table)


def axis_s_rung_row(table, number):
    if not table:
        return None
    for row in table.get("rungs") or []:
        if row.get("rung") == rung_name("S", number):
            return row
    return None


def axis_z_rung_row(table, number):
    if not table:
        return None
    for row in table.get("rungs") or []:
        if row.get("rung") == rung_name("Z", number):
            return row
    return None


def wake_probability(table, number):
    row = axis_z_rung_row(table, number)
    if row is None:
        raise EngineError(
            AXIS_Z_CODE, "axis_z.json has no Z%s rung" % number)
    return float(row["wake_probability"])


def axis_s_tool(table, number):
    row = axis_s_rung_row(table, number)
    if row is None:
        return None
    tool = (row.get("tags") or {}).get("tool")
    return tool if isinstance(tool, str) else None


def normalize_ceiling(value, prefix, maximum, what):
    """{actor_id: rung_int}; a bare rung binds to '*' (resolved by
    the caller to the ignited/sole actor)."""
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        return {"*": parse_rung(value, prefix, maximum, what)}
    if not isinstance(value, dict) or not value:
        raise EngineError(
            "axes_ceiling_invalid", "%s must name an actor and a rung" % what
        )
    if "rung" in value:
        actor = value.get("actor") or "*"
        return {str(actor): parse_rung(value["rung"], prefix, maximum, what)}
    out = {}
    for actor, rung in value.items():
        out[str(actor)] = parse_rung(rung, prefix, maximum, what)
    return out


def achieved_index(store_map, actor, prefix, maximum):
    """Achieved rung index for one actor (0 = nothing achieved)."""
    raw = (store_map or {}).get(str(actor))
    if raw is None:
        return 0
    try:
        return parse_rung(raw, prefix, maximum, allow_zero=True)
    except EngineError:
        return 0


def axis_s_max(table):
    return len((table or {}).get("rungs") or [])


def axis_z_max(table):
    return len((table or {}).get("rungs") or [])


def axis_s_a2_max(table):
    raw = (table or {}).get("a2_max_rung")
    if raw is None:
        return axis_s_max(table)
    return parse_rung(raw, "S", axis_s_max(table), "a2_max_rung")


def rung_exclusive(table, number):
    row = axis_s_rung_row(table, number)
    compat = ((row or {}).get("tags") or {}).get("compat") or {}
    return compat.get("exclusive") is True


def axis_z_internal(table, number):
    row = axis_z_rung_row(table, number)
    tags = (row or {}).get("tags") or {}
    return tags.get("internal_channel") is True


def check_s_ceiling(table, actor, ceiling, achieved, obedience, abc_columns):
    """Direction s_ceiling gate for one actor. Raises EngineError."""
    if ceiling > achieved + 1:
        raise EngineError(
            "axis_s_ceiling_exceeded",
            "s_ceiling S%s for %s exceeds achieved S%s + 1"
            % (ceiling, actor, achieved),
        )
    a2_max = axis_s_a2_max(table)
    if ceiling > a2_max:
        columns = abc_columns if isinstance(abc_columns, dict) else {}
        a1 = columns.get("A1") or {}
        if not (_is_int(a1.get("b_ceiling")) and a1["b_ceiling"] > 0):
            raise EngineError(
                "axis_s_a2_cap_exceeded",
                "s_ceiling S%s exceeds the A2 cap S%s and the direction "
                "carries no A1 column" % (ceiling, a2_max),
            )
    check_stage_gate(table, actor, ceiling, obedience)


def check_stage_gate(table, actor, rung, obedience):
    """Obedience stage gate for configured actors; non-tool rungs exempt.

    Gates come from config.stage_gated_actors ({actor: {stage:
    threshold}}), falling back to the table's stage_gates block.
    """
    gates = (config_mod.current().get("stage_gated_actors") or {}).get(str(actor))
    if not isinstance(gates, dict):
        table_gates = (table or {}).get("stage_gates") or {}
        gates = table_gates.get(str(actor)) if isinstance(table_gates, dict) else None
    if not isinstance(gates, dict):
        return
    tool = axis_s_tool(table, rung)
    if tool not in gates:
        return
    threshold = gates[tool]
    value = obedience if isinstance(obedience, (int, float)) else 0
    if value < threshold:
        raise EngineError(
            "axis_s_stage_gate",
            "%s %s rung S%s needs obedience >= %s, current %s"
            % (actor, tool, rung, threshold, value),
        )


def check_z_ceiling(actor, ceiling, achieved, z_min=None):
    if ceiling > achieved + 1:
        raise EngineError(
            "axis_z_ceiling_exceeded",
            "z_ceiling Z%s for %s exceeds achieved Z%s + 1"
            % (ceiling, actor, achieved),
        )
    if z_min is not None and ceiling < z_min:
        raise EngineError(
            "axis_z_ceiling_exceeded",
            "z_ceiling Z%s for %s is below the entry start Z%s"
            % (ceiling, actor, z_min),
        )


def wake_roll(segment_id, grain, rung, probability):
    """One beat's deterministic wake die, stamped on the record."""
    seed = "|".join(
        [WAKE_VERSION, str(segment_id), str(grain), rung_name("Z", rung)]
    )
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    roll = int.from_bytes(digest[:8], "big") / float(1 << 64)
    return {
        "z_rung": rung_name("Z", rung),
        "p": float(probability),
        "roll": roll,
        "woke": roll < float(probability),
    }


def shame_act_for_s(table, rung):
    """Shame behavior item derived from an S rung's pack tags.

    The rung may declare tags.shame_act directly; otherwise the act
    derives from its exposure label via config.exposure_acts, else
    None when the rung's exposure state is ambiguous.
    """
    row = axis_s_rung_row(table, rung)
    if row is None:
        return None
    tags = row.get("tags") or {}
    if isinstance(tags.get("shame_act"), str) and tags["shame_act"]:
        return tags["shame_act"]
    exposure = tags.get("exposure")
    if exposure:
        mapped = (config_mod.current().get("exposure_acts") or {}).get(exposure)
        return str(mapped) if mapped else "exposure"
    if tags.get("channel") in (
            config_mod.current().get("internal_channels") or []):
        return "contact_close"
    return None


def equivalent_b(table, coordinates_for_actor, target_a):
    """Highest B in target_a whose behavior class the actor has
    proven in any A (cross-A class transfer), 0 when none."""
    classes = set(abc_mod.proven_classes(table, coordinates_for_actor or {}))
    best = 0
    for b in range(0, abc_mod.max_b(table, target_a) + 1):
        cell = abc_mod.cell_of(table, target_a, b)
        if cell and cell["class"] in classes:
            best = b
    return best


def pool_initial_coord(table, coordinates_for_actor, a):
    """Pool starting coordinate for one A: achieved B in that A
    (or the proven-class equivalent B when that A sits at B0) minus
    2, floored at B1, C0."""
    achieved = (coordinates_for_actor or {}).get(a) or {}
    base = achieved.get("b") if _is_int(achieved.get("b")) else 0
    if base <= 0:
        base = equivalent_b(table, coordinates_for_actor, a)
    return {"b": max(1, base - 2), "c": 0}


def pool_coord_for(store, table, actor, a):
    """Stored pool coordinate for (actor, A), or the initial
    coordinate computed from the ABC achieved track."""
    scene = ((store or {}).get("scene_coordinates") or {}).get("pool") or {}
    row = scene.get(str(actor)) or {}
    coord = row.get(a) if isinstance(row, dict) else None
    if (
        isinstance(coord, dict)
        and _is_int(coord.get("b"))
        and _is_int(coord.get("c"))
    ):
        return {"b": coord["b"], "c": coord["c"]}
    coordinates = ((store or {}).get("coordinates") or {}).get(str(actor)) or {}
    return pool_initial_coord(table, coordinates, a)


def pool_next_coord(table, coord, a):
    return abc_mod.next_rung(
        table, {"a": a, "b": coord["b"], "c": coord["c"]}
    )


def coord_exceeds(landed, ceiling_coord):
    """True when landed {b,c} sits above ceiling {b,c} (same A)."""
    if ceiling_coord is None:
        return True
    return (int(landed["b"]), int(landed.get("c") or 0)) > (
        int(ceiling_coord["b"]),
        int(ceiling_coord.get("c") or 0),
    )
