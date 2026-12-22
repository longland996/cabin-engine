"""Interaction-channel rules: opaque, pack-configured channels.

Program owns all numbers; cabins declare only labels/facts.
- Sensitivity is initial values only, no development stock. The
  channel set, names, and sensitivity curve are content-pack data
  (character params + config.sensitivity defaults); the engine does
  not know what any channel concretely is.
- Shame boosts sensitivity x(1+shame*0.01); scene tension boosts
  sensitivity x(1+0.5*(tension/100)^2); multiplied, uncapped.
- Internal channels (config.internal_channels) are independent of
  everything; surface groups (config.channel_groups) drop the
  surface channel when the group's core channel is present.
- Scene tension is a scene property derived from the ABC coordinate.
- The development track is an opaque pack-configured accumulator:
  interaction minutes on its channel advance its units toward a
  developed threshold (config.development_track).
"""

from __future__ import annotations

from engine import config as config_mod

PARAM_VERSION = "2.1"

SCENE_TENSION_BASE = {"A1": 20, "A2": 50, "A3": 80}
OBSERVATION_TAGS = (
    "scan_present", "listen", "watch_doors_windows", "watch_phone",
    "watch_clothing", "watch_time",
)
DURATION_FORMS = {"sustained": 0.6, "intermittent": 0.3}


def track_config():
    track = config_mod.current().get("development_track") or {}
    return track if isinstance(track, dict) else {}


def group_channels(channels):
    """Drop surface channels whose group core is also present."""
    groups = config_mod.current().get("channel_groups") or []
    present = {c.get("channel") for c in channels or []}
    drop = {
        surface for surface, core in groups
        if core in present and surface in present
    }
    return [c for c in channels or [] if c.get("channel") not in drop]


def scene_tension(a, b, c, c_top, base_table=None):
    base = (base_table or SCENE_TENSION_BASE).get(a, 20)
    value = base + 2 * int(b or 0)
    if c_top and int(c or 0) * 2 > int(c_top):
        value += 5
    return min(100, value)


def tension_band(value):
    if value > 65:
        return "high"
    if value >= 35:
        return "mid"
    return "low"


def observation_required(value):
    band = tension_band(value)
    return {"high": 2, "mid": 1, "low": 0}[band]


def shame_sensitivity_factor(shame):
    return 1.0 + float(shame or 0) * 0.01


def tension_sensitivity_factor(tension):
    t = float(tension or 0) / 100.0
    return 1.0 + 0.5 * t * t


def strain_label(units):
    """Pack-labelled strain band for the development track."""
    track = track_config()
    labels = track.get("strain_labels") or []
    value = float(units if units is not None else track.get("initial") or 0)
    chosen = None
    for row in labels:
        if isinstance(row, (list, tuple)) and len(row) == 2:
            if value >= float(row[0]):
                chosen = str(row[1])
    if chosen is not None:
        return chosen
    return "developed" if track_developed(units) else "undeveloped"


def track_developed(units):
    threshold = track_config().get("developed_at")
    if threshold is None:
        return False
    return float(units or 0) >= float(threshold)


def body_bands(current, track_units=None):
    """Qualitative band labels for the cabin pack; never numbers."""
    def band(name, cuts, words):
        v = (current or {}).get(name)
        v = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
        for cut, word in zip(cuts, words):
            if v < cut:
                return word
        return words[-1]
    return {
        "pleasure_residue_band": band(
            "pleasure", (1, 30, 60, 80),
            ("none", "low", "mid", "high", "critical")),
        "shame_band": band(
            "shame", (20, 50, 80), ("low", "mid", "high", "extreme")),
        "fatigue_band": band(
            "fatigue", (20, 50, 80), ("low", "mid", "high", "extreme")),
        "track_development_state": (
            "developed" if track_developed(track_units) else "undeveloped"),
        "strain_band": strain_label(track_units),
    }
