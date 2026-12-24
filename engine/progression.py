"""Repeated-event progression: achieved bands and opaque tracks.

The same actor meeting the protagonist again in the same kind of
scene does not start from zero: landed coordinates, bands, and axis
rungs ratchet and are read back as proven routes. Scene classes,
pool mappings, band tables, and the development track are content-
pack data (config); the engine knows only the ratchet mechanism.

Everything here is computed by the program from landed facts at
settlement. The store lives at the dataset root as
`progression.json`; a dataset without the file reads as empty.
Bands only ever rise and a segment is booked at most once
(`processed_segments`).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from engine import config as config_mod


def scene_classes():
    rows = config_mod.current().get("scene_classes") or []
    return tuple(str(r) for r in rows) or ("other",)


def _pairs(key):
    rows = config_mod.current().get(key) or []
    out = []
    for row in rows:
        if isinstance(row, (list, tuple)) and len(row) == 2:
            out.append((str(row[0]), str(row[1])))
    return tuple(out)


def shame_act_bands():
    rows = config_mod.current().get("shame_act_bands") or {}
    return rows if isinstance(rows, dict) else {}


def stimulus_bands():
    rows = config_mod.current().get("stimulus_bands") or {}
    return rows if isinstance(rows, dict) else {}


def track_config():
    track = config_mod.current().get("development_track") or {}
    return track if isinstance(track, dict) else {}


CONTACT_FACT_TYPES = frozenset(
    ("tease_or_touch", "exposure", "physical_intimacy", "close_no_peak")
)

SENSITIVITY_DEV_PER_SEGMENT = 0.1
SENSITIVITY_DEV_CAP = 1.0
CROSS_SCENE_DISCOUNT = 20


def empty_store():
    return {
        "pairs": {},
        "processed_segments": [],
        # ABC achieved coordinates: {actor: {A: {b, c}}}.
        "coordinates": {},
        # Axis-S / axis-Z achieved tracks: {actor: "S5" / "Z5"}.
        "axis_s_coordinates": {},
        "axis_z_coordinates": {},
        # Scene achieved coordinates:
        # {"pool": {actor: {A: {b, c}}}} (per-A, see axes).
        "scene_coordinates": {},
        # Development track: {subject: {"units": initial, "minutes": 0.0}}
        "development_track": {},
        # Archived sensitivity development: preserved
        # verbatim, read ONLY to recompute legacy segments.
        "sensitivity_dev_archived": {},
    }


def normalize_store(doc):
    """Coerce a loaded progression document to the store shape."""
    store = empty_store()
    if not isinstance(doc, dict):
        return store
    pairs = doc.get("pairs")
    if isinstance(pairs, dict):
        for key, row in pairs.items():
            if not isinstance(row, dict):
                continue
            scenes = {}
            raw_scenes = row.get("scenes")
            if isinstance(raw_scenes, dict):
                for scene, entry in raw_scenes.items():
                    if scene not in scene_classes() or not isinstance(entry, dict):
                        continue
                    scenes[scene] = {
                        "band": int(entry.get("band") or 0),
                        "count": int(entry.get("count") or 0),
                        "last": entry.get("last"),
                    }
            store["pairs"][str(key)] = {
                "scenes": scenes,
                "global_band": int(row.get("global_band") or 0),
            }
    # Archived sensitivity development; preserved for legacy recompute.
    archived = doc.get("sensitivity_dev_archived") or doc.get("sensitivity_dev")
    if isinstance(archived, dict):
        for cid, row in archived.items():
            if isinstance(row, dict):
                store["sensitivity_dev_archived"][str(cid)] = {
                    str(channel): float(amount)
                    for channel, amount in row.items()
                    if isinstance(amount, (int, float))
                    and not isinstance(amount, bool)
                }
    track = doc.get("development_track")
    if isinstance(track, dict):
        for cid, row in track.items():
            if isinstance(row, dict):
                initial = track_config().get("initial") or 0
                store["development_track"][str(cid)] = {
                    "units": float(row.get("units", initial) or 0),
                    "minutes": float(row.get("minutes") or 0),
                }
    processed = doc.get("processed_segments")
    if isinstance(processed, list):
        store["processed_segments"] = [str(item) for item in processed]
    coordinates = doc.get("coordinates")
    if isinstance(coordinates, dict):
        for actor, per_a in coordinates.items():
            if not isinstance(per_a, dict):
                continue
            row = {}
            for a, coord in per_a.items():
                if a not in ("A1", "A2", "A3") or not isinstance(coord, dict):
                    continue
                b, c = coord.get("b"), coord.get("c")
                if isinstance(b, int) and isinstance(c, int):
                    row[a] = {"b": b, "c": c}
            if row:
                store["coordinates"][str(actor)] = row
    for key, prefix in (
        ("axis_s_coordinates", "S"),
        ("axis_z_coordinates", "Z"),
    ):
        raw = doc.get(key)
        if isinstance(raw, dict):
            for actor, rung in raw.items():
                if isinstance(rung, int) and not isinstance(rung, bool):
                    number = rung
                elif isinstance(rung, str) and rung[:1].upper() == prefix and rung[1:].isdigit():
                    number = int(rung[1:])
                else:
                    continue
                if number >= 0:
                    store[key][str(actor)] = "%s%s" % (prefix, number)
    scene_coordinates = doc.get("scene_coordinates")
    if isinstance(scene_coordinates, dict):
        for scene, per_actor in scene_coordinates.items():
            if not isinstance(per_actor, dict):
                continue
            scene_row = {}
            for actor, per_a in per_actor.items():
                if not isinstance(per_a, dict):
                    continue
                row = {}
                for a, coord in per_a.items():
                    if a not in ("A1", "A2", "A3") or not isinstance(coord, dict):
                        continue
                    b, c = coord.get("b"), coord.get("c")
                    if isinstance(b, int) and isinstance(c, int):
                        row[a] = {"b": b, "c": c}
                if row:
                    scene_row[str(actor)] = row
            if scene_row:
                store["scene_coordinates"][str(scene)] = scene_row
    return store


def load_store(root):
    """Read <root>/progression.json; a missing file is an empty store."""
    path = Path(root) / "progression.json"
    if not path.is_file():
        return empty_store()
    with path.open(encoding="utf-8") as handle:
        return normalize_store(json.load(handle))


def classify_scene(segment):
    """Scene class of one segment record, decided by the program.

    Pool mappings (config.pool_scene_classes) win, except pools in
    config.strong_activity_override_pools where a strong activity
    keyword (config.strong_activity_scenes) outranks the mapping.
    Pool-less segments fall through to config.activity_scenes;
    anything else is "other".
    """
    if not isinstance(segment, dict):
        return "other"
    pools = []
    basis = segment.get("basis")
    if isinstance(basis, dict) and isinstance(basis.get("seed_pools"), list):
        pools.extend(str(pool) for pool in basis["seed_pools"])
    screening = segment.get("seed_screening")
    if isinstance(screening, dict) and isinstance(screening.get("pools"), list):
        for row in screening["pools"]:
            if isinstance(row, dict) and row.get("pool_id"):
                pools.append(str(row["pool_id"]))
    activity = segment.get("activity")
    if not isinstance(activity, str):
        activity = ""
    pool_scenes = config_mod.current().get("pool_scene_classes") or {}
    override = set(config_mod.current().get("strong_activity_override_pools") or [])
    for pool in pools:
        scene = pool_scenes.get(pool) if isinstance(pool_scenes, dict) else None
        if scene is None:
            continue
        if pool in override:
            for keyword, strong_scene in _pairs("strong_activity_scenes"):
                if keyword in activity:
                    return strong_scene
        return str(scene)
    for keyword, scene in _pairs("activity_scenes"):
        if keyword in activity:
            return scene
    return "other"


def _contact_actor_candidates(settlement_facts, subject):
    """Non-subject ids named by this segment's contact facts for `subject`."""
    candidates = set()
    for fact in settlement_facts or []:
        if not isinstance(fact, dict) or fact.get("type") not in CONTACT_FACT_TYPES:
            continue
        involved = set()
        participants = fact.get("participants")
        if isinstance(participants, list):
            involved.update(str(pid) for pid in participants)
        if fact.get("subject"):
            involved.add(str(fact["subject"]))
        if fact.get("from"):
            involved.add(str(fact["from"]))
        if fact.get("to"):
            involved.add(str(fact["to"]))
        if subject not in involved:
            continue
        candidates.update(involved - {subject})
    return candidates


def segment_outcome(shame_events, stimulus_facts, settlement_facts):
    """One segment's landed outcome, computed from its facts.

    Returns (pair_bands, dev_channels): pair_bands maps
    (actor, subject) -> the highest progression band actually landed between
    them this segment; dev_channels maps subject -> the set of channels
    appearing in any of the protagonist stimulus spans this segment.

    Attribution: a shame event names its actor outright. A stimulus
    fact attributes to the one participant who is not its subject;
    several others make the fact unusable for pair bands (ambiguous);
    no other participant falls back to the segment's contact facts —
    when they name exactly one non-subject person in total, that
    person is the actor, otherwise the fact books no pair band.
    Development channels are collected regardless of attribution.
    """
    pair_bands = {}
    dev_channels = {}
    for event in shame_events or []:
        if not isinstance(event, dict):
            continue
        subject = event.get("subject")
        actor = event.get("actor")
        acts = event.get("acts")
        if not subject or not actor or actor == subject or not isinstance(acts, list):
            continue
        band = 0
        for act in acts:
            band = max(band, shame_act_bands().get(act, 0))
        if band > 0:
            key = (str(actor), str(subject))
            pair_bands[key] = max(pair_bands.get(key, 0), band)
    fallback_cache = {}
    for fact in stimulus_facts or []:
        if not isinstance(fact, dict) or fact.get("type") != "stimulus":
            continue
        subject = fact.get("subject")
        if not subject:
            continue
        subject = str(subject)
        channels = fact.get("channels")
        if not isinstance(channels, list):
            channels = []
            if fact.get("stimulus") and fact.get("channel"):
                channels = [{"stimulus": fact["stimulus"], "channel": fact["channel"]}]
        channels = dev_channels.setdefault(subject, set())
        band = 0
        for channel in channels:
            if not isinstance(channel, dict):
                continue
            if channel.get("channel"):
                channels.add(str(channel["channel"]))
            band = max(band, stimulus_bands().get(channel.get("stimulus"), 0))
        if band <= 0:
            continue
        participants = fact.get("participants")
        if not isinstance(participants, list) or not participants:
            participants = [subject]
        others = []
        for pid in participants:
            pid = str(pid)
            if pid != subject and pid not in others:
                others.append(pid)
        actor = None
        if len(others) == 1:
            actor = others[0]
        elif len(others) == 0:
            if subject not in fallback_cache:
                fallback_cache[subject] = _contact_actor_candidates(
                    settlement_facts, subject
                )
            candidates = fallback_cache[subject]
            if len(candidates) == 1:
                actor = next(iter(candidates))
        if actor is None:
            continue
        key = (actor, subject)
        pair_bands[key] = max(pair_bands.get(key, 0), band)
    return pair_bands, dev_channels


def apply_segment(
    store,
    *,
    segment_id,
    scene_class,
    date,
    shame_events=None,
    stimulus_facts=None,
    settlement_facts=None,
    characters=None,
    landed_coordinates=None,
    axis_s_landings=None,
    axis_z_landings=None,
    scene_landings=None,
    scene_initials=None,
):
    """Book one settled segment into the store. Idempotent.

    Returns a new store; the input is not mutated. A segment already
    in `processed_segments` books nothing again. Pair bands ratchet
    (max only); `count` grows by one per segment whose landed band
    for that pair is above 0. Sensitivity values are initial pack data; only the opaque
    development track accumulates.
    """
    out = normalize_store(copy.deepcopy(store) if isinstance(store, dict) else None)
    segment_id = str(segment_id)
    if segment_id in out["processed_segments"]:
        return out
    if scene_class not in scene_classes():
        scene_class = "other"
    pair_bands, dev_channels = segment_outcome(
        shame_events, stimulus_facts, settlement_facts
    )
    for (actor, subject), band in sorted(pair_bands.items()):
        if band <= 0:
            continue
        key = "%s->%s" % (actor, subject)
        row = out["pairs"].setdefault(key, {"scenes": {}, "global_band": 0})
        entry = row["scenes"].setdefault(
            scene_class, {"band": 0, "count": 0, "last": None}
        )
        entry["band"] = max(int(entry["band"]), int(band))
        entry["count"] = int(entry["count"]) + 1
        entry["last"] = date
        row["global_band"] = max(
            int(row["global_band"]),
            max(int(item["band"]) for item in row["scenes"].values()),
        )
    # Development track: interaction minutes on the configured
    # configured channel advances development-track units (config.development_track:
    # channel / initial / max / minutes_per_unit). No configured
    # channel means the track is inert.
    track = track_config()
    track_channel = track.get("channel")
    if track_channel:
        initial = float(track.get("initial") or 0)
        maximum = track.get("max")
        per_unit = float(track.get("minutes_per_unit") or 60)
        for fact in stimulus_facts or []:
            if not isinstance(fact, dict) or fact.get("type") != "stimulus":
                continue
            chans = fact.get("channels") or []
            if not any(isinstance(c, dict) and c.get("channel") == track_channel for c in chans):
                continue
            subject = str(fact.get("subject") or "")
            if not subject:
                continue
            row = out["development_track"].setdefault(
                subject, {"units": initial, "minutes": 0.0})
            row["minutes"] = round(float(row["minutes"]) + float(fact.get("duration_min") or 0), 6)
            while per_unit > 0 and row["minutes"] >= per_unit and (maximum is None or row["units"] < float(maximum)):
                row["minutes"] = round(row["minutes"] - per_unit, 6)
                row["units"] = float(row["units"]) + 1
                if maximum is not None:
                    row["units"] = min(float(maximum), row["units"])
    # Achieved ABC coordinates ratchet per (actor, A) from the
    # segment's engine-stamped landed coordinates. B above wins; B
    # equal keeps the higher C. Never decreases.
    for actor, coords in sorted((landed_coordinates or {}).items()):
        per_a = out["coordinates"].setdefault(str(actor), {})
        for coord in coords or []:
            if not isinstance(coord, dict):
                continue
            a, b, c = coord.get("a"), coord.get("b"), coord.get("c")
            if a not in ("A1", "A2", "A3"):
                continue
            if not (isinstance(b, int) and isinstance(c, int)):
                continue
            current = per_a.get(a)
            if current is None or (b, c) > (current["b"], current["c"]):
                per_a[a] = {"b": b, "c": c}
    # Axis-S / axis-Z achieved tracks ratchet from the segment's
    # certified s_rung / pre-wake z_rung landings. Only ever rises.
    for key, landings, prefix in (
        ("axis_s_coordinates", axis_s_landings, "S"),
        ("axis_z_coordinates", axis_z_landings, "Z"),
    ):
        for actor, rungs in sorted((landings or {}).items()):
            current_raw = out[key].get(str(actor)) or "%s0" % prefix
            current = int(str(current_raw)[1:])
            for rung in rungs or []:
                if isinstance(rung, dict):
                    rung = rung.get("rung")
                if isinstance(rung, str) and rung[:1].upper() == prefix and rung[1:].isdigit():
                    number = int(rung[1:])
                elif isinstance(rung, int) and not isinstance(rung, bool):
                    number = rung
                else:
                    continue
                if number >= 0:
                    current = max(current, number)
            out[key][str(actor)] = "%s%s" % (prefix, current)
    # Scene achieved coordinates. `scene_initials`
    # seeds a scene row the first time (the -2 initial coordinate);
    # landed coordinates then ratchet per (actor, A), never down,
    # and the -2 rule never applies again once stored.
    for scene, per_actor in sorted((scene_initials or {}).items()):
        scene_row = out["scene_coordinates"].setdefault(str(scene), {})
        for actor, per_a in sorted((per_actor or {}).items()):
            row = scene_row.setdefault(str(actor), {})
            for a, coord in sorted((per_a or {}).items()):
                if a in ("A1", "A2", "A3") and a not in row and isinstance(coord, dict):
                    row[a] = {"b": int(coord["b"]), "c": int(coord["c"])}
    for scene, per_actor in sorted((scene_landings or {}).items()):
        scene_row = out["scene_coordinates"].setdefault(str(scene), {})
        for actor, coords in sorted((per_actor or {}).items()):
            row = scene_row.setdefault(str(actor), {})
            for coord in coords or []:
                if not isinstance(coord, dict):
                    continue
                a, b, c = coord.get("a"), coord.get("b"), coord.get("c")
                if a not in ("A1", "A2", "A3"):
                    continue
                if not (isinstance(b, int) and isinstance(c, int)):
                    continue
                current = row.get(a)
                if current is None or (b, c) > (current["b"], current["c"]):
                    row[a] = {"b": b, "c": c}
    out["processed_segments"].append(segment_id)
    return out


def _read_json_file(path):
    try:
        with Path(path).open(encoding="utf-8") as handle:
            doc = json.load(handle)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def backfill_store(root):
    """Initialise a store from a dataset's already-closed segments.

    Runs the very same `apply_segment` booking used at settlement,
    in day order (segment start, then id), over every archived
    segment. Sources per segment: the archived record's facts, the
    work stimulus document (facts and shame events), and the work
    facts document. Only the returned store is new — callers write
    it to `progression.json`; no existing dataset file is touched.
    """
    root = Path(root)
    characters = {}
    char_dir = root / "characters"
    if char_dir.is_dir():
        for path in sorted(char_dir.glob("*.json")):
            doc = _read_json_file(path)
            if doc is not None:
                cid = doc.get("id")
                characters[str(cid) if isinstance(cid, str) and cid else path.stem] = doc
    records = []
    archive_dir = root / "archive"
    if archive_dir.is_dir():
        for path in sorted(archive_dir.glob("segment_*.json")):
            doc = _read_json_file(path)
            if doc is None:
                continue
            seg_id = doc.get("segment_id")
            if not isinstance(seg_id, str) or not seg_id:
                seg_id = path.stem[len("segment_"):]
            records.append((str(doc.get("start") or ""), seg_id, doc))
    records.sort(key=lambda item: (item[0], item[1]))
    store = empty_store()
    for _start, seg_id, archived in records:
        stimulus_facts = []
        settlement_facts = []
        seen_stimulus = set()
        seen_settlement = set()

        def add_facts(rows, *, stimulus):
            for fact in rows or []:
                if not isinstance(fact, dict) or not fact.get("id"):
                    continue
                seen = seen_stimulus if stimulus else seen_settlement
                if str(fact["id"]) in seen:
                    continue
                seen.add(str(fact["id"]))
                (stimulus_facts if stimulus else settlement_facts).append(fact)

        shame_events = []
        # Mirror settlement booking (_read_stimulus_doc): a
        # multi_daily segment books no stimulus, so a stimulus
        # document left by a pre-rewalk escalated incarnation must
        # not leak into the recomputation either.
        stim_doc = None
        if archived.get("segment_class") != "multi_daily":
            stim_doc = _read_json_file(root / "work" / seg_id / "stimulus.json")
        if stim_doc is not None:
            add_facts(stim_doc.get("facts"), stimulus=True)
            if isinstance(stim_doc.get("shame_events"), list):
                shame_events = [
                    row for row in stim_doc["shame_events"] if isinstance(row, dict)
                ]
        facts_doc = _read_json_file(root / "work" / seg_id / "facts.json")
        if facts_doc is not None:
            add_facts(
                [f for f in facts_doc.get("facts") or [] if isinstance(f, dict) and f.get("type") == "stimulus"],
                stimulus=True,
            )
            add_facts(facts_doc.get("facts"), stimulus=False)
        add_facts(
            [f for f in archived.get("facts") or [] if isinstance(f, dict) and f.get("type") == "stimulus"],
            stimulus=True,
        )
        add_facts(archived.get("facts"), stimulus=False)
        # Stimulus facts are settlement facts too (they sit in both
        # documents); the outcome scan filters by type, so one merged
        # list serves both parameters.
        merged = list(settlement_facts)
        known_ids = {str(f.get("id")) for f in merged}
        for fact in stimulus_facts:
            if str(fact.get("id")) not in known_ids:
                merged.append(fact)
        start = archived.get("start")
        store = apply_segment(
            store,
            segment_id=seg_id,
            scene_class=classify_scene(archived),
            date=str(start)[:10] if isinstance(start, str) and start else None,
            shame_events=shame_events,
            stimulus_facts=merged,
            settlement_facts=merged,
            characters=characters,
        )
    return store


def pair_bands_for(store, actor, subject, scene_class):
    """{scene_band, global_band, effective_band} for one directed pair.

    The effective band carries the cross-scene transfer: the global
    best discounted by one band (-20), floored at 0.
    """
    store = normalize_store(store)
    row = store["pairs"].get("%s->%s" % (actor, subject)) or {}
    scenes = row.get("scenes") or {}
    scene_band = int((scenes.get(scene_class) or {}).get("band") or 0)
    global_band = int(row.get("global_band") or 0)
    effective = max(scene_band, global_band - CROSS_SCENE_DISCOUNT, 0)
    return {
        "scene_band": scene_band,
        "global_band": global_band,
        "effective_band": effective,
    }


def progression_section(store, segment, participants, protagonist, table=None):
    """The progression block for direction-input and derivation packs.

    One row per other participant: what they have already landed with
    the protagonist, in this segment's scene class and overall.
    """
    scene_class = classify_scene(segment)
    rows = {}
    coordinates = {}
    if protagonist:
        for pid in participants or []:
            pid = str(pid)
            if pid == str(protagonist):
                continue
            rows[pid] = pair_bands_for(store, pid, str(protagonist), scene_class)
            # Achieved coordinates + program-given next rung +
            # cross-A proven behavior classes (class-tag transfer).
            per_a = dict(
                (normalize_store(store)["coordinates"].get(pid) or {})
            )
            entry = {"coordinates": per_a}
            if table is not None:
                from engine import abc as abc_mod

                entry["proven_classes"] = abc_mod.proven_classes(table, per_a)
                entry["next_rungs"] = {
                    a: abc_mod.next_rung(
                        table, {"a": a, "b": coord["b"], "c": coord["c"]}
                    )
                    for a, coord in sorted(per_a.items())
                }
            coordinates[pid] = entry
    normalized = normalize_store(store)
    others = [
        str(pid) for pid in participants or []
        if protagonist and str(pid) != str(protagonist)
    ]
    return {
        "scene_class": scene_class,
        "pairs": rows,
        "abc_coordinates": coordinates,
        # Achieved tracks for the other participants.
        "axis_s_coordinates": {
            pid: normalized["axis_s_coordinates"].get(pid, "S0") for pid in others
        },
        "axis_z_coordinates": {
            pid: normalized["axis_z_coordinates"].get(pid, "Z0") for pid in others
        },
        "scene_coordinates": {
            scene: {
                pid: per_actor[pid]
                for pid in others
                if pid in per_actor
            }
            for scene, per_actor in normalized["scene_coordinates"].items()
        },
    }


def effective_sensitivity(character, dev_row=None):
    """Initial sensitivity values: config defaults under character values."""
    defaults = config_mod.current().get("sensitivity") or {}
    merged = dict(defaults) if isinstance(defaults, dict) else {}
    params = character.get("params") if isinstance(character, dict) else None
    table = params.get("sensitivity") if isinstance(params, dict) else None
    if isinstance(table, dict):
        merged.update(table)
    return merged


def apply_development(characters, store, param_version="2.1"):
    """Deep-copy a characters map with effective sensitivity merged in.

    Current regime: initial values only. Legacy segments recompute
    as generated: base + archived development capped at base+1.
    """
    if not isinstance(characters, dict):
        return characters
    merged = copy.deepcopy(characters)
    legacy = param_version not in ("2.1", "2.2")
    dev_store = {}
    if legacy and isinstance(store, dict):
        dev_store = (store.get("sensitivity_dev_archived")
                     or store.get("sensitivity_dev") or {})
    for cid, character in merged.items():
        if not isinstance(character, dict):
            continue
        params = character.get("params")
        if not isinstance(params, dict) or not isinstance(
            params.get("sensitivity"), dict
        ):
            continue
        if legacy:
            dev = dev_store.get(cid) if isinstance(dev_store, dict) else None
            dev = dev if isinstance(dev, dict) else {}
            table = {}
            for channel, base in params["sensitivity"].items():
                amount = dev.get(channel)
                if (isinstance(amount, (int, float))
                        and not isinstance(amount, bool)):
                    table[channel] = round(
                        float(base) + min(float(amount),
                                          SENSITIVITY_DEV_CAP), 6)
                else:
                    table[channel] = base
            params["sensitivity"] = table
        else:
            params["sensitivity"] = effective_sensitivity(character)
    return merged
