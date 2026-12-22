"""Clothing system.

Wardrobe pools live in ``wardrobe.json`` (pack data). Daily outfits
are program-selected deterministically from the day registered
weather (config.weather_location names the place, if any): persons
in config.daily_varying_characters vary daily with no repeat of
yesterday outer combination, template persons rotate, and
config.fixed_outfit_characters never change. The wardrobe spec
mode per person decides which rule applies.

State shape: ``clothing_layers`` keyed by config.clothing_layers,
each layer ``{name, color, features}`` or ``None``. The free-text
``clothing`` cell is derived from the layers by the program.

Visibility: inner layers (config.inner_layers) are data-invisible
to other characters. Derivation packages carry only outer layers
of other participants; an inner layer becomes visible to a viewer
only through a declared ``inner_visible`` beat record with a holds
basis, recorded in ``weather.json`` visibility for that date and
reset the next day.
"""

import copy
import hashlib
import json
from datetime import date as _date
from pathlib import Path

from engine import config as config_mod
from engine.errors import EngineError

def layers():
    rows = config_mod.current().get("clothing_layers") or []
    return tuple(str(r) for r in rows) or ("coat", "top", "bottom", "inner_top", "inner_bottom", "shoes")


def inner_layers():
    rows = config_mod.current().get("inner_layers") or []
    return tuple(str(r) for r in rows)


def outer_layers():
    return tuple(layer for layer in layers() if layer not in inner_layers())

BANDS = (
    ("severe", "severe cold", 5),
    ("cold", "cold", 12),
    ("cool", "cool", 19),
    ("warm", "warm", 26),
    ("hot", "hot", None),
)

def scene_change_keywords():
    rows = config_mod.current().get("scene_change_keywords") or []
    return tuple(str(r) for r in rows)



def band_for_high(high):
    for band_id, _name, cap in BANDS:
        if cap is None or high <= cap:
            return band_id
    return "hot"


def band_name(band_id):
    for bid, name, _cap in BANDS:
        if bid == band_id:
            return name
    return band_id


def load_wardrobe(datadir):
    path = Path(datadir) / "wardrobe.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EngineError("wardrobe_invalid", "wardrobe.json unreadable: %s" % exc)


def load_weather(datadir):
    path = Path(datadir) / "weather.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def validate_layers(layer_map, what="clothing_layers", code="clothing_invalid"):
    if not isinstance(layer_map, dict):
        raise EngineError(code, "%s must be an object" % what)
    extra = [k for k in layer_map if k not in layers()]
    missing = [k for k in layers() if k not in layer_map]
    if extra or missing:
        raise EngineError(
            code,
            "%s keys must be exactly %s (extra=%s missing=%s)"
            % (what, ",".join(layers()), extra, missing),
        )
    for layer in layers():
        item = layer_map[layer]
        if item is None:
            continue
        if not isinstance(item, dict):
            raise EngineError(code, "%s.%s must be an object or null" % (what, layer))
        for field in ("name", "color", "features"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise EngineError(
                    code, "%s.%s.%s must be nonempty text" % (what, layer, field)
                )
    return True


def derive_clothing_text(layer_map):
    if not isinstance(layer_map, dict):
        return ""
    names = []
    for layer in layers():
        item = layer_map.get(layer)
        if isinstance(item, dict) and item.get("name"):
            names.append(item["name"])
    if not names:
        return "No clothing recorded."
    return ", ".join(names) + "; fully dressed."


def outer_combo(layer_map):
    if not isinstance(layer_map, dict):
        return None
    return tuple(
        (layer_map.get(layer) or {}).get("name") if isinstance(layer_map.get(layer), dict) else None
        for layer in outer_layers()
    )


def visible_view(layer_map, visible_inner=()):
    """What another character may read: outer layers plus any inner
    layer that has turned visible to that viewer."""
    if not isinstance(layer_map, dict):
        return None
    view = {}
    for layer in outer_layers():
        view[layer] = copy.deepcopy(layer_map.get(layer))
    for layer in inner_layers():
        if layer in visible_inner:
            view[layer] = copy.deepcopy(layer_map.get(layer))
    return view


def inner_item_names(layer_map):
    names = {}
    if isinstance(layers, dict):
        for layer in inner_layers():
            item = layer_map.get(layer)
            if isinstance(item, dict) and item.get("name"):
                names[layer] = item["name"]
    return names


def _seed_int(*parts):
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def _pick(pool, band, precip, weekday, seed_parts):
    candidates = []
    for item in pool or []:
        if item is None:
            continue
        bands = item.get("bands")
        if bands and band not in bands:
            continue
        if precip and item.get("precip_avoid"):
            continue
        if item.get("weekend_only") and weekday < 5:
            continue
        if item.get("weekday_only") and weekday >= 5:
            continue
        candidates.append(item)
    if not candidates:
        return None
    idx = _seed_int(*seed_parts) % len(candidates)
    return candidates[idx], candidates, idx


def _clean_item(item):
    if item is None:
        return None
    return {
        "name": item["name"],
        "color": item.get("color") or "",
        "features": item.get("features") or "",
    }


def select_outfit(wardrobe, character_id, date_str, band, precip=False,
                  yesterday_outer=None):
    """Deterministic daily outfit for one character.

    Returns (layers, label).  Daily-variation persons draw each layer
    from their pools by date seed; if the outer combination equals
    yesterday's, the top advances to the next candidate.  Template
    persons rotate by period; fixed persons never change.
    """
    persons = (wardrobe or {}).get("persons") or {}
    spec = persons.get(character_id)
    if spec is None:
        return None, None
    day = _date.fromisoformat(date_str)
    weekday = day.weekday()
    mode = spec.get("mode")
    if mode == "daily":
        pools = spec.get("pools") or {}
        outfit = {}
        picked = {}
        for layer in layers():
            result = _pick(
                pools.get(layer), band, precip, weekday,
                (date_str, character_id, layer),
            )
            if result is None:
                layer_map[layer] = None
                picked[layer] = (None, [], 0)
            else:
                item, candidates, idx = result
                layer_map[layer] = _clean_item(item)
                picked[layer] = (item, candidates, idx)
        top_item = picked["top"][0]
        if top_item is not None and top_item.get("dress"):
            layer_map["bottom"] = None
        if yesterday_outer is not None and outer_combo(outfit) == tuple(yesterday_outer):
            # Advance the top (or bottom if top has no alternative)
            # so the outer combination differs from yesterday's.
            for layer in ("top", "bottom", "coat", "shoes"):
                item, candidates, idx = picked[layer]
                if len(candidates) > 1:
                    nxt = candidates[(idx + 1) % len(candidates)]
                    layer_map[layer] = _clean_item(nxt)
                    if layer == "top":
                        layer_map["bottom"] = None if nxt.get("dress") else layer_map["bottom"]
                        if not nxt.get("dress") and layer_map["bottom"] is None:
                            result = _pick(
                                pools.get("bottom"), band, precip, weekday,
                                (date_str, character_id, "bottom"),
                            )
                            layer_map["bottom"] = _clean_item(result[0]) if result else None
                    break
        return outfit, spec.get("label") or "daily outfit"
    if mode in ("template", "fixed"):
        templates = spec.get("templates") or []
        if not templates:
            return None, None
        if mode == "fixed":
            template = templates[0]
        else:
            period = int(spec.get("period_days") or 3)
            idx = (day.toordinal() // period) % len(templates)
            template = templates[idx]
        outfit = {layer: _clean_item((template.get("layers") or {}).get(layer))
                  for layer in layers()}
        coat_by_band = template.get("coat_by_band") or spec.get("coat_by_band") or {}
        if band in coat_by_band:
            layer_map["coat"] = _clean_item(coat_by_band[band])
        elif band in ("warm", "hot") and not spec.get("coat_all_bands"):
            # Template coats are cold-weather layers unless declared
            # otherwise; scene coats (scene coats) keep via coat_by_band.
            if coat_by_band:
                layer_map["coat"] = None
        return outfit, template.get("label") or spec.get("label")
    return None, None


def seasonal_fallback(wardrobe, date_str):
    month = str(_date.fromisoformat(date_str).month)
    table = (wardrobe or {}).get("seasonal_fallback") or {}
    row = table.get(month) or {"high": 15, "low": 8, "precip_prob": 30, "code": 3}
    return {
        "date": date_str,
        "high": row["high"],
        "low": row["low"],
        "precip_prob": row.get("precip_prob"),
        "code": row.get("code"),
        "source": "fallback",
    }


def apply_clothing_change(start_layers, changes, what="clothing_change"):
    """Validate and apply declared intraday clothing changes.

    Each row {layer, from, to, reason}: ``from`` must equal the
    current layer item (or null), ``to`` is the new item or null.
    Inner-layer changes require an outer-layer change in the same
    declaration set or a scene-change reason.
    Returns the end layers.
    """
    if changes is None:
        return copy.deepcopy(start_layers)
    if not isinstance(changes, list):
        raise EngineError("clothing_invalid", "%s must be a list" % what)
    end_layers = copy.deepcopy(start_layers)
    changed = set()
    reasons = []
    for i, row in enumerate(changes):
        if not isinstance(row, dict):
            raise EngineError("clothing_invalid", "%s[%s] must be an object" % (what, i))
        layer = row.get("layer")
        if layer not in layers():
            raise EngineError(
                "clothing_invalid", "%s[%s].layer must be one of %s" % (what, i, layers())
            )
        reason = row.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise EngineError(
                "clothing_invalid", "%s[%s].reason must be nonempty text" % (what, i)
            )
        reasons.append(reason)
        current = layer_map.get(layer)
        declared_from = row.get("from")
        if _item_key(declared_from) != _item_key(current):
            raise EngineError(
                "clothing_change_mismatch",
                "%s[%s] %s from=%s does not match segment-start layer %s"
                % (what, i, layer, _item_key(declared_from), _item_key(current)),
            )
        to = row.get("to")
        if to is not None:
            validate_layers({**{l: None for l in layers()}, layer: to},
                            what="%s[%s].to" % (what, i))
            to = _clean_item(to)
        layer_map[layer] = to
        changed.add(layer)
    inner_changed = changed & set(inner_layers())
    outer_changed = changed & set(outer_layers())
    if inner_changed and not outer_changed:
        if not any(kw in reason for reason in reasons for kw in scene_change_keywords()):
            raise EngineError(
                "clothing_invariant_violation",
                "inner-layer change %s without outer-layer change or "
                "scene-change reason" % sorted(inner_changed),
            )
    validate_layers(end_layers, what="clothing_layers(end)")
    return end_layers


def _item_key(item):
    if not isinstance(item, dict):
        return None
    return item.get("name")


def visibility_for(weather_doc, date_str, viewer, owner):
    """Inner layers of ``owner`` visible to ``viewer`` on ``date_str``."""
    if not isinstance(weather_doc, dict):
        return set()
    rows = ((weather_doc.get("visibility") or {}).get(date_str)) or []
    return {
        row["layer"]
        for row in rows
        if isinstance(row, dict)
        and row.get("viewer") == viewer
        and row.get("owner") == owner
        and row.get("layer") in inner_layers()
    }
