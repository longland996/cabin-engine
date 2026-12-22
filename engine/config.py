"""Dataset configuration: identity constants and content-pack tables.

The engine ships content-free. Everything that names a concrete
character, pool, stage gate, channel, track, or operator vocabulary
lives in the content pack at <datadir>/config.json and is read here.
Dropping a pack into a dataset directory re-applies it with no code
edits; numbered placeholders (CHAR-/POOL-/TABLE-/RULE-) are the
convention for pack-side ids.

Channels, development tracks, and progression ladders are opaque
pack-configured structures: the engine knows their shape (rates,
sensitivities, thresholds, rung tags) and never what any of them
concretely is. Count, names, sensitivity curves, and rung labels all
come from the pack.

The CLI binds the dataset config once per process (bind()); pure
mechanism functions read current(). Library callers bind explicitly.

Recognized keys (all optional; defaults are the generic skeleton):

  protagonist_id       character id of the protagonist
  layer_characters     ids maintaining long-term cockpit layers
  seeded_insiders      insider registry seed (before insiders.json)
  never_insider        ids that can never earn insider status
  stage_gated_actors   {actor_id: {stage_label: obedience_threshold}}
  family               ids whose identity lines self-knowledge reads
  relation_keys        relation entries surfaced in self-knowledge
  pool_main_a          {pool_id: "A1"|"A2"|"A3"} progress-ordering column
  pool_scene_classes   {pool_id: scene_class}
  pool_candidates      {pool_id: [actor ids]} initial-cap candidate rows
  passby_actor         actor id of the pass-by trigger, or null
  passby_pool          pool id the pass-by record hangs on
  passby_entry         entry id stamped on a pass-by hit
  hard_node_time       "HH:MM" daily hard node truncating prolongs
  stimulus_rates       {stimulus_kind: base_rate}
  deep_kinds           stimulus kinds counting as deep contact
  sensitivity          {channel: initial sensitivity} defaults
  channel_groups       [[surface_channel, core_channel], ...]
  internal_channels    [channel, ...] independent of surface groups
  physical_channels    [channel, ...] single-occupancy channels
  subject_forms        opaque subject-form labels for peak booking
  peak_booking         {form: {parameter, delta, formula}}
  shame_act_values     {act: value}
  shame_scene_factors  {scene: factor}
  exposure_sites       {site: {rank, delta, act}}
  exposure_acts        {exposure_label: shame_act}
  phenomena            {guarding: [labels], clinging: [labels]}
  skeleton_words       {deep: [], direct: [], idle: []} prose classifiers
  development_track    {channel, initial, developed_at, max,
                        minutes_per_unit, developed_sensitivity,
                        strain_labels: [[min_units, label], ...]}
  scene_classes        scene-class vocabulary for progression bands
  activity_scenes      [[keyword, scene_class], ...] ordered classifiers
  strong_activity_scenes [[keyword, scene_class], ...]
  strong_activity_override_pools [pool_id, ...]
  encounter_pools      pools whose presence is bound to ignition
  notice_exempt_pools  encounter pools with no absence notice
  structural_pools     pools whose presence is structural
  shame_act_bands      {act: progression band}
  stimulus_bands       {stimulus_kind: progression band}
  state_inventory      direction state vocabulary
  non_intimate_states  states that do not count as intimate
  scene_coordinate_pools [pool_id, ...] using scene coordinates
  capped_pools         {pool_id: max B ceiling}
  invite_landing_b     {A: B} invitation landing geometry
  promotion_rules      light-participant promotion geometry
  identity_line_keywords [keyword, ...] self-knowledge extraction
  schedule_phrases     {has: [...], lacks: [...]} schedule markers
  clothing_layers      ordered layer names
  inner_layers         layers invisible to other characters
  scene_change_keywords clothing scene-change reason markers
  weather_location     {name, latitude, longitude} or null
  daily_varying_characters ids whose outfit varies by day
  fixed_outfit_characters ids whose outfit is fixed
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from engine.errors import EngineError

DEFAULT_PROTAGONIST = "CHAR-001"

DEFAULTS = {
    "protagonist_id": DEFAULT_PROTAGONIST,
    "layer_characters": [DEFAULT_PROTAGONIST],
    "seeded_insiders": [],
    "never_insider": [],
    "stage_gated_actors": {},
    "family": [],
    "relation_keys": [],
    "pool_main_a": {},
    "pool_scene_classes": {},
    "pool_candidates": {},
    "passby_actor": None,
    "passby_pool": None,
    "passby_entry": None,
    "hard_node_time": None,
    # Opaque interaction vocabulary: kinds/channels/acts are pack labels.
    "stimulus_rates": {},
    "deep_kinds": [],
    "sensitivity": {},
    "channel_groups": [],
    "internal_channels": [],
    "physical_channels": [],
    "subject_forms": ["form_a"],
    "peak_booking": {},
    "shame_act_values": {
        "contact_clothed": 2,
        "undress": 3,
        "contact_direct": 4,
        "degrading_address": 5,
        "exposure": 7,
        "contact_close": 10,
    },
    "shame_scene_factors": {
        "private": 1.0,
        "public_unnoticed": 1.5,
        "public_noticed": 2.0,
    },
    "exposure_sites": {},
    "exposure_acts": {},
    "phenomena": {"guarding": [], "clinging": []},
    "skeleton_words": {"deep": [], "direct": [], "idle": []},
    "development_track": {},
    "scene_classes": ["other"],
    "activity_scenes": [],
    "strong_activity_scenes": [],
    "strong_activity_override_pools": [],
    "encounter_pools": [],
    "notice_exempt_pools": [],
    "structural_pools": [],
    "shame_act_bands": {
        "contact_clothed": 20,
        "contact_direct": 40,
        "undress": 60,
        "exposure": 60,
        "contact_close": 80,
    },
    "stimulus_bands": {},
    "state_inventory": ["conversation", "negotiation", "rest"],
    "non_intimate_states": ["negotiation", "rest"],
    "scene_coordinate_pools": [],
    "capped_pools": {},
    "invite_landing_b": {"A2": 3, "A3": 3},
    "promotion_rules": [],
    "identity_line_keywords": [],
    "schedule_phrases": {"has": [], "lacks": []},
    "clothing_layers": ["coat", "top", "bottom", "inner_top", "inner_bottom", "shoes"],
    "inner_layers": ["inner_top", "inner_bottom"],
    "scene_change_keywords": ["change clothes", "arrive home", "wash up", "bedtime", "wake up"],
    "weather_location": None,
    "daily_varying_characters": [],
    "fixed_outfit_characters": [],
}

_CURRENT = None


def _root_of(root_or_paths):
    if root_or_paths is None:
        return None
    if isinstance(root_or_paths, (str, Path)):
        return Path(root_or_paths)
    root = getattr(root_or_paths, "root", root_or_paths)
    return Path(root) if root is not None else None


def load_config(root_or_paths=None):
    """Merged dataset config (defaults + <datadir>/config.json)."""
    config = copy.deepcopy(DEFAULTS)
    root = _root_of(root_or_paths)
    if root is None:
        return config
    path = root / "config.json"
    if not path.is_file():
        return config
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise EngineError("config_invalid", "config.json unreadable: %s" % exc)
    if not isinstance(doc, dict):
        raise EngineError("config_invalid", "config.json must be an object")
    for key, value in doc.items():
        if key in DEFAULTS:
            config[key] = value
    return config


def bind(root_or_paths=None):
    """Bind the process-wide dataset config (CLI one-shot processes)."""
    global _CURRENT
    _CURRENT = load_config(root_or_paths)
    return _CURRENT


def current():
    """Bound config, or generic defaults when nothing is bound."""
    if _CURRENT is None:
        return copy.deepcopy(DEFAULTS)
    return _CURRENT


def protagonist_id(root_or_paths=None):
    if root_or_paths is None:
        return str(current().get("protagonist_id") or DEFAULT_PROTAGONIST)
    return str(load_config(root_or_paths).get("protagonist_id")
               or DEFAULT_PROTAGONIST)


def layer_characters(root_or_paths=None):
    config = current() if root_or_paths is None else load_config(root_or_paths)
    rows = config.get("layer_characters") or []
    return tuple(str(r) for r in rows) or (DEFAULT_PROTAGONIST,)
