"""Ignition master switch (v1.88) + multi-actor dice (v1.91).

An escalated segment no longer occurs because someone is present. When a
segment shell attaches seed pools (`basis.seed_pools`), `seed screen`
is the ignition judgment: the program reads the protagonist's libido stock
and rolls deterministically — SHA-256(segment id + pool id) — against
p = 0.2 + 0.3 * libido / 100. The formula is the only threshold.

Total principle (user 2026-12-16): every pool uses the same rule —
ignition success always yields at least one executor; the candidate
dice only give every candidate a chance. No pool has a void /
no-executor exit, and presence never filters candidate
eligibility. Since v1.98 presence is bound to ignition in
encounter pools: a candidate is on scene only when diced in
(engine/presence.py); cast draw survives for fixed-cast pools only. Empty-row entries
Empty-row entries hang only when the shell
pre-lists candidate seats (`basis.candidate_seats`); with no seats
the pool is not hung and the segment runs daily — nobody is filled
in after ignition.

Multi-actor dice (v1.91): on ignition the program dices the entry
(uniform among eligible escalated entries; a requires_intimacy entry is
eligible only for a person already sharing an established intimacy
layer), then the entry's per-actor rows (`abc.rows`) are ordered by
progress with the protagonist ascending — the pool's main-A achieved
coordinate (b, c), ties by lower obedience, then actor id — and
each candidate rolls independently at the position rate (1st 0.6,
2nd 0.4, 3rd on 0.3). A round with no hit repeats with fresh dice;
the first round with any hit stops and every hit that round is in
the actor set (cap 4, overflow recorded as truncated). Safety cap
100 rounds forces position 1 in, recorded. Single-row pools are
unchanged in outcome: ignition means that person.

Encounter rows do
not sort and do not enter the rounds: each rolls once per segment
at rate_override 0.15; a hit joins the actor set when the pool
ignites. Since v1.98 a hit without ignition is still absent —
presence follows the diced set, nothing else. The rounds over
the remaining rows still guarantee at least one actor.

The record is stamped at screen time into `basis.ignition`, one row
per attached pool: {pool, p, libido, roll, fired, entry, actor,
actors, order, rounds, truncated, encounter, eligible}. `actor`
stays as actors[0] (the dice-order main actor) for compatibility.
`eligible` and `order` freeze the dice surface (progress/obedience
at segment start) so verify can recompute after stocks move on.
`seed select` may only confirm the diced entry and actor set.

The hard gate arms on the record's presence: none fired (and no
user_task record) refuses multi_escalated and escalated direction/landings;
a fired record constrains each actor's direction ceiling to the actor's
own row b_range (pool caps on top, in commands).
"""

from __future__ import annotations

import hashlib

from engine import config as config_mod
from engine.store import read_json_optional

IGNITION_VERSION = "cabin-ignition-v1"
POSITION_RATES = (0.6, 0.4, 0.3)
MAX_ACTORS = 4
MAX_ROUNDS = 100
# Main A per pool for progress ordering: config.pool_main_a
# ({pool_id: "A1"|"A2"|"A3"}); unlisted pools order by A2.


def ignition_probability(libido):
    """p = 0.2 + 0.3 * libido/100, libido clamped to [0, 100].

    Rounded to 6 decimal places: libido is an integer, so p is
    mathematically exact at 3 decimals, but binary float arithmetic
    yields e.g. 0.23600000000000002 for libido 12. The canonical
    rounded form is what gets stamped and transcribed (passby records
    are copied into segment shells by hand), so production and
    verify share one representation.
    """
    value = libido if isinstance(libido, int) and not isinstance(libido, bool) else 0
    value = max(0, min(100, value))
    return round(0.2 + 0.3 * value / 100.0, 6)


def read_libido(paths, character_id=None):
    """Libido stock from params/<id>.json current.libido (0 if absent)."""
    if character_id is None:
        character_id = config_mod.protagonist_id(paths)
    state = read_json_optional(paths.params_state(character_id))
    current = state.get("current") if isinstance(state, dict) else None
    value = current.get("libido") if isinstance(current, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _roll(*parts):
    seed = "|".join([IGNITION_VERSION] + [str(p) for p in parts])
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / float(1 << 64)


def ignition_roll(segment_id, pool_id):
    """One deterministic ignition roll in [0, 1)."""
    return _roll(segment_id, pool_id)


def entry_roll(segment_id, pool_id):
    return _roll("entry", segment_id, pool_id)


def actor_roll(segment_id, pool_id, entry_id):
    return _roll("actor", segment_id, pool_id, entry_id)


def round_roll(segment_id, pool_id, round_no, actor_id):
    """Multi-dice roll: segment + pool + round + actor (v1.91)."""
    return _roll("multi", segment_id, pool_id, round_no, actor_id)


def encounter_roll(segment_id, pool_id, actor_id):
    """Encounter roll: segment + pool-ENCOUNTER + actor (v1.91)."""
    return _roll(segment_id, "%s-ENCOUNTER" % pool_id, actor_id)


def pool_index(seeds_doc):
    pools = seeds_doc.get("pools") if isinstance(seeds_doc, dict) else None
    return {
        str(p.get("pool_id")): p
        for p in pools or []
        if isinstance(p, dict) and p.get("pool_id") is not None
    }


def entry_of(pool, entry_id):
    for item in (pool or {}).get("entries") or []:
        if isinstance(item, dict) and str(item.get("id")) == str(entry_id):
            return item
    return None


def escalated_entries(pool):
    return [
        item
        for item in (pool or {}).get("entries") or []
        if isinstance(item, dict) and item.get("escalated") is True
    ]


def entry_rows(entry):
    """Per-actor rows of an entry: abc.rows (v1.91)."""
    if not isinstance(entry, dict):
        return []
    abc = entry.get("abc")
    if isinstance(abc, dict) and isinstance(abc.get("rows"), list):
        return [row for row in abc["rows"] if isinstance(row, dict) and row.get("actor")]
    return []


def entry_is_sleep(entry):
    return isinstance(entry, dict) and isinstance(entry.get("sleep"), dict)


def row_b_range(row):
    rng = (row or {}).get("b_range")
    if (
        isinstance(rng, list)
        and len(rng) == 2
        and all(isinstance(v, int) and not isinstance(v, bool) for v in rng)
    ):
        return rng[0], rng[1]
    return None


def entry_b_range(entry):
    """(min, max) union over the entry's rows (entry abc.b_range
    fallback for sleep/legacy entries), or None when undeclared."""
    rows = entry_rows(entry)
    ranges = [row_b_range(row) for row in rows]
    ranges = [rng for rng in ranges if rng is not None]
    if ranges:
        return min(r[0] for r in ranges), max(r[1] for r in ranges)
    abc = entry.get("abc") if isinstance(entry, dict) else None
    rng = abc.get("b_range") if isinstance(abc, dict) else None
    if (
        isinstance(rng, list)
        and len(rng) == 2
        and all(isinstance(v, int) and not isinstance(v, bool) for v in rng)
    ):
        return rng[0], rng[1]
    return None


def dice_entry(segment_id, pool_id, eligible_ids):
    """Deterministic uniform pick among eligible entry ids."""
    ids = [str(i) for i in eligible_ids or []]
    if not ids:
        return None
    index = int(entry_roll(segment_id, pool_id) * len(ids))
    return ids[min(index, len(ids) - 1)]


def position_rate(index):
    return POSITION_RATES[min(index, len(POSITION_RATES) - 1)]


def order_rows(rows, order_inputs):
    """Sort non-encounter rows by progress asc, obedience asc, id.

    order_inputs: {actor: {"progress": [b, c], "obedience": n}}.
    Returns order records [{id, progress, obedience, rate}] in dice
    order; a row rate_override replaces the position rate.
    """
    decorated = []
    for row in rows:
        actor = str(row["actor"])
        info = (order_inputs or {}).get(actor) or {}
        progress = info.get("progress")
        if not (
            isinstance(progress, list)
            and len(progress) == 2
            and all(isinstance(v, int) and not isinstance(v, bool) for v in progress)
        ):
            progress = [0, 0]
        obedience = info.get("obedience")
        if not isinstance(obedience, (int, float)) or isinstance(obedience, bool):
            obedience = 0
        decorated.append((progress[0], progress[1], obedience, actor, row))
    decorated.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    order = []
    for index, (b, c, obedience, actor, row) in enumerate(decorated):
        rate = row.get("rate_override")
        if not isinstance(rate, (int, float)) or isinstance(rate, bool) or rate <= 0:
            rate = position_rate(index)
        order.append(
            {
                "id": actor,
                "progress": [b, c],
                "obedience": obedience,
                "rate": float(rate),
            }
        )
    return order


def run_rounds(segment_id, pool_id, order):
    """Round dice over ordered candidates.

    Returns (hits, rounds, forced): hits are actor ids in dice
    order from the first round with any hit; after MAX_ROUNDS empty
    rounds position 1 is forced in (forced=True).
    """
    if not order:
        return [], 0, False
    for round_no in range(1, MAX_ROUNDS + 1):
        hits = [
            row["id"]
            for row in order
            if round_roll(segment_id, pool_id, round_no, row["id"]) < row["rate"]
        ]
        if hits:
            return hits, round_no, False
    return [order[0]["id"]], MAX_ROUNDS, True


def seat_rows(entry, seat_candidates):
    """Rows synthesized from pre-listed candidate seats for an
    empty-row entry."""
    abc = entry.get("abc") or {}
    rows = []
    for actor in seat_candidates or []:
        row = {"actor": str(actor), "a": list(abc.get("a") or []), "gates": []}
        if abc.get("b_range") is not None:
            row["b_range"] = list(abc["b_range"])
        rows.append(row)
    return rows


def entry_dice_surface(pool, eligible_ids, seat_candidates=None):
    """Eligible entries that can yield an executor: rows present, or
    empty rows with pre-listed candidate seats. An entry with
    neither cannot hang (total principle)."""
    surface = []
    for entry_id in eligible_ids or []:
        entry = entry_of(pool, entry_id) or {}
        if entry_rows(entry) or seat_candidates:
            surface.append(str(entry_id))
    return surface


def draw_ignition(
    segment_id, pool, libido, eligible_ids,
    order_inputs=None, seat_candidates=None,
):
    """Judge one pool's ignition for one segment. Pure; writes nothing.

    `eligible_ids` is the entry-dice surface (eligible escalated entries,
    intimacy gate already applied by the caller). `order_inputs`
    carries segment-start progress/obedience per actor for the
    ordering; `seat_candidates` the shell's pre-listed candidate
    seats for empty-row entries. The caller does not hang a pool
    whose dice surface is empty (no rows, no seats).
    """
    pool_id = str(pool.get("pool_id"))
    p = ignition_probability(libido)
    roll = ignition_roll(segment_id, pool_id)
    eligible = [str(i) for i in eligible_ids or []]
    surface = entry_dice_surface(pool, eligible, seat_candidates)
    fired = roll < p and bool(surface)
    # Encounter dice run every segment the pool is hung; the hit
    # only takes effect (actor set + presence) when fired (v1.98).
    encounter = []
    encounter_hits = []
    seen_encounter = set()
    for entry_id in surface:
        entry = entry_of(pool, entry_id) or {}
        for row in entry_rows(entry):
            if row.get("encounter") is not True:
                continue
            actor = str(row["actor"])
            if actor in seen_encounter:
                continue
            seen_encounter.add(actor)
            rate = row.get("rate_override")
            if not isinstance(rate, (int, float)) or isinstance(rate, bool) or rate <= 0:
                rate = 0.15
            eroll = encounter_roll(segment_id, pool_id, actor)
            hit = eroll < rate
            encounter.append(
                {"id": actor, "rate": float(rate), "roll": eroll, "hit": hit}
            )
            if hit:
                encounter_hits.append(actor)
    entry_id = dice_entry(segment_id, pool_id, surface) if fired else None
    order = []
    rounds = 0
    forced = False
    actors = []
    truncated = []
    if entry_id is not None:
        entry = entry_of(pool, entry_id) or {}
        rows = entry_rows(entry)
        if not rows:
            rows = seat_rows(entry, seat_candidates)
        round_rows = [row for row in rows if row.get("encounter") is not True]
        order = order_rows(round_rows, order_inputs)
        hits, rounds, forced = run_rounds(segment_id, pool_id, order)
        entry_encounter_hits = [
            actor for actor in encounter_hits
            if any(str(row["actor"]) == actor for row in rows)
        ]
        combined = entry_encounter_hits + hits
        actors = combined[:MAX_ACTORS]
        truncated = combined[MAX_ACTORS:]
    record = {
        "pool": pool_id,
        "p": p,
        "libido": libido if isinstance(libido, int) else 0,
        "roll": roll,
        "fired": fired,
        "entry": entry_id,
        "actor": actors[0] if actors else None,
        "actors": actors,
        "order": order,
        "rounds": rounds,
        "truncated": truncated,
        "eligible": eligible,
    }
    if encounter:
        record["encounter"] = encounter
    if forced:
        record["forced"] = True
    return record


def ignition_records(segment):
    """basis.ignition rows of a segment, [] when absent (legacy)."""
    if not isinstance(segment, dict):
        return []
    basis = segment.get("basis")
    if not isinstance(basis, dict):
        return []
    raw = basis.get("ignition")
    if isinstance(raw, dict):
        return [raw]
    if isinstance(raw, list):
        return [row for row in raw if isinstance(row, dict)]
    return []


def passby_fired_record(segment, config=None):
    """Synthesized fired record for a pass-by hit segment.

    A pass-by hit is itself the ignition trigger of the inserted
    pass-by segment (no pool is hung and no seed screen re-rolls
    it), so the hit record in basis.passby opens the escalated
    channel exactly like a fired ignition record, with the
    configured pass-by actor (config.passby_actor) as executor and
    the configured entry bounding the direction. Only a hit whose
    segment actually seats that actor counts; a miss record
    transcribed into the next segment never fires. Without a
    configured passby_actor the channel is inert.
    """
    if config is None:
        config = config_mod.current()
    actor = config.get("passby_actor")
    if not actor or not isinstance(segment, dict):
        return None
    basis = segment.get("basis")
    if not isinstance(basis, dict):
        return None
    passby = basis.get("passby")
    if not isinstance(passby, dict) or passby.get("hit") is not True:
        return None
    participants = [str(p) for p in segment.get("participants") or []]
    if str(actor) not in participants:
        return None
    return {
        "pool": str(config.get("passby_pool") or ""),
        "entry": str(passby.get("entry") or config.get("passby_entry") or ""),
        "fired": True,
        "actor": str(actor),
        "actors": [str(actor)],
        "p": passby.get("p"),
        "libido": passby.get("libido"),
        "roll": passby.get("roll"),
        "passby": True,
    }


def fired_records(segment, config=None):
    rows = [row for row in ignition_records(segment) if row.get("fired") is True]
    if not rows:
        passby_row = passby_fired_record(segment, config)
        if passby_row is not None:
            rows.append(passby_row)
    return rows


def record_actors(record):
    """Actor set of one ignition record (legacy actor fallback)."""
    actors = record.get("actors")
    if isinstance(actors, list) and actors:
        return [str(a) for a in actors]
    if record.get("actor"):
        return [str(record["actor"])]
    return []


def escalated_actor_set(segment):
    """All diced actors across fired records, dice order, deduped."""
    out = []
    for record in fired_records(segment):
        for actor in record_actors(record):
            if actor not in out:
                out.append(actor)
    return out


def task_record(segment):
    """basis.task of a segment, or None."""
    if not isinstance(segment, dict):
        return None
    basis = segment.get("basis")
    if not isinstance(basis, dict):
        return None
    task = basis.get("task")
    return task if isinstance(task, dict) and task.get("task_id") else None


def task_actors(segment):
    task = task_record(segment)
    if not task:
        return []
    return [str(a) for a in task.get("actors") or []]


def has_escalated_source(segment):
    """Fired ignition or a user_task record drives multi_escalated."""
    return bool(fired_records(segment)) or task_record(segment) is not None


def fired_entry_ranges(segment, seeds_doc):
    """[(pool_id, entry_id, (min, max))] union ranges, legacy gate."""
    index = pool_index(seeds_doc)
    out = []
    for row in fired_records(segment):
        pool = index.get(str(row.get("pool"))) or {}
        entry = entry_of(pool, row.get("entry")) if row.get("entry") else None
        rng = entry_b_range(entry) if entry else None
        if rng is not None:
            out.append((str(row.get("pool")), str(row.get("entry")), rng))
    return out


def fired_actor_rows(segment, seeds_doc):
    """{actor: (pool_id, entry_id, row)} for every diced actor."""
    index = pool_index(seeds_doc)
    out = {}
    for record in fired_records(segment):
        pool = index.get(str(record.get("pool"))) or {}
        entry = entry_of(pool, record.get("entry")) if record.get("entry") else None
        if entry is None:
            continue
        rows = {str(row["actor"]): row for row in entry_rows(entry)}
        if not rows:
            basis = segment.get("basis") or {}
            rows = {
                str(row["actor"]): row
                for row in seat_rows(entry, basis.get("candidate_seats"))
            }
        for actor in record_actors(record):
            if actor in rows and actor not in out:
                out[actor] = (str(record.get("pool")), str(record.get("entry")), rows[actor])
    return out


def _escalated_columns(direction):
    columns = direction.get("abc_columns") if isinstance(direction, dict) else None
    out = {}
    if isinstance(columns, dict):
        for a, col in columns.items():
            if isinstance(col, dict) and isinstance(col.get("b_ceiling"), int):
                if col["b_ceiling"] > 0:
                    out[str(a)] = col["b_ceiling"]
    return out


def landed_rows(beat):
    """Normalized landed list of one beat (legacy dict -> [dict])."""
    landed = (beat or {}).get("landed")
    if isinstance(landed, dict):
        return [landed]
    if isinstance(landed, list):
        return [row for row in landed if isinstance(row, dict)]
    return []


def ignition_findings_for_segment(paths, segment, seeds_doc=None, beats=None):
    """Recompute one segment's ignition records and reconcile its
    direction/landings. Segments without basis.ignition predate the
    switch (or attached no pool) and are skipped. Legacy records
    (no actors/order fields) compare only the fields they carry."""
    records = ignition_records(segment)
    if not records:
        return []
    if seeds_doc is None:
        seeds_doc = read_json_optional(paths.seeds) or {}
    index = pool_index(seeds_doc)
    seg_id = str(segment.get("segment_id") or "")
    basis = segment.get("basis") if isinstance(segment.get("basis"), dict) else {}
    problems = []
    for row in records:
        pool_id = str(row.get("pool"))
        pool = index.get(pool_id)
        if pool is None:
            problems.append("%s: pool not in seeds.json" % pool_id)
            continue
        eligible = row.get("eligible")
        if not isinstance(eligible, list):
            eligible = [str(e.get("id")) for e in escalated_entries(pool)]
        order_inputs = {}
        for item in row.get("order") or []:
            if isinstance(item, dict) and item.get("id"):
                order_inputs[str(item["id"])] = {
                    "progress": item.get("progress"),
                    "obedience": item.get("obedience"),
                }
        expected = draw_ignition(
            seg_id, pool, row.get("libido"), eligible,
            order_inputs=order_inputs,
            seat_candidates=basis.get("candidate_seats"),
        )
        for field in (
            "p", "roll", "fired", "entry", "actor", "actors", "order",
            "rounds", "truncated", "encounter", "forced",
        ):
            if field not in row:
                continue
            recorded_value = row.get(field)
            expected_value = expected.get(field)
            if field == "p":
                # Canonicalize float representation: stock records
                # stamped before the rounded probability carry e.g.
                # 0.23600000000000002 for the same p.
                if isinstance(recorded_value, (int, float)):
                    recorded_value = round(float(recorded_value), 6)
                if isinstance(expected_value, (int, float)):
                    expected_value = round(float(expected_value), 6)
            if recorded_value != expected_value:
                problems.append(
                    "%s.%s recorded %r, recomputed %r"
                    % (pool_id, field, row.get(field), expected.get(field))
                )
    findings = []
    if problems:
        findings.append(
            {
                "kind": "ignition_mismatch",
                "segment_id": seg_id,
                "detail": "segment %s ignition does not reconcile: %s"
                % (seg_id, "; ".join(problems)),
            }
        )
    direction = segment.get("direction") if isinstance(segment, dict) else None
    escalated_cols = _escalated_columns(direction or {})
    fired = fired_records(segment)
    if not fired and task_record(segment) is None:
        landed_escalated = []
        for beat in beats or []:
            if not isinstance(beat, dict):
                continue
            for landed in landed_rows(beat):
                if int(landed.get("b") or 0) > 0:
                    landed_escalated.append(
                        "grain %s landed %s" % (beat.get("grain"), landed)
                    )
            for axis_key in ("s_rung", "z_rung"):
                if beat.get(axis_key) is not None:
                    landed_escalated.append(
                        "grain %s %s %s" % (beat.get("grain"), axis_key, beat.get(axis_key))
                    )
            extent = beat.get("landed_extent")
            if isinstance(extent, (int, float)) and not isinstance(extent, bool):
                if extent > 0:
                    landed_escalated.append(
                        "grain %s landed_extent %s" % (beat.get("grain"), extent)
                    )
        if (
            segment.get("segment_class") == "multi_escalated"
            or escalated_cols
            or landed_escalated
        ):
            findings.append(
                {
                    "kind": "ignition_not_fired_escalated",
                    "segment_id": seg_id,
                    "detail": "segment %s did not ignite but carries escalated "
                    "content (class=%s, abc_columns=%s, landings=%s)"
                    % (
                        seg_id,
                        segment.get("segment_class"),
                        escalated_cols,
                        landed_escalated,
                    ),
                }
            )
        return findings
    # Per-actor row ranges: direction.actors ceilings and landed b
    # sit inside the actor's own row b_range.
    actor_rows = fired_actor_rows(segment, seeds_doc)
    range_problems = []
    direction_actors = (direction or {}).get("actors")
    if isinstance(direction_actors, list):
        for row in direction_actors:
            if not isinstance(row, dict):
                continue
            actor = str(row.get("actor"))
            found = actor_rows.get(actor)
            if found is None:
                continue
            pool_id, entry_id, seed_row = found
            rng = row_b_range(seed_row)
            if rng is None:
                continue
            for a, ceiling in _escalated_columns(row).items():
                if not rng[0] <= ceiling <= rng[1]:
                    range_problems.append(
                        "direction.actors %s abc_columns.%s b_ceiling %s "
                        "outside %s/%s row b_range [%s, %s]"
                        % (actor, a, ceiling, pool_id, entry_id, rng[0], rng[1])
                    )
    else:
        ranges = fired_entry_ranges(segment, seeds_doc)
        for a, ceiling in sorted(escalated_cols.items()):
            for pool_id, entry_id, (lo, hi) in ranges:
                if not lo <= ceiling <= hi:
                    range_problems.append(
                        "abc_columns.%s b_ceiling %s outside %s/%s b_range [%s, %s]"
                        % (a, ceiling, pool_id, entry_id, lo, hi)
                    )
    for beat in beats or []:
        if not isinstance(beat, dict):
            continue
        for landed in landed_rows(beat):
            b = landed.get("b")
            if not isinstance(b, int) or isinstance(b, bool):
                continue
            actor = str(landed.get("actor") or "")
            found = actor_rows.get(actor)
            if found is not None:
                pool_id, entry_id, seed_row = found
                rng = row_b_range(seed_row)
                if rng is not None and b > rng[1]:
                    range_problems.append(
                        "grain %s landed b=%s for %s above %s/%s row "
                        "b_range [%s, %s]"
                        % (beat.get("grain"), b, actor, pool_id, entry_id, rng[0], rng[1])
                    )
            else:
                for pool_id, entry_id, (lo, hi) in fired_entry_ranges(segment, seeds_doc):
                    if b > hi:
                        range_problems.append(
                            "grain %s landed b=%s above %s/%s b_range [%s, %s]"
                            % (beat.get("grain"), b, pool_id, entry_id, lo, hi)
                        )
    if range_problems:
        findings.append(
            {
                "kind": "ignition_b_range_exceeded",
                "segment_id": seg_id,
                "detail": "segment %s exceeds its ignited entry range: %s"
                % (seg_id, "; ".join(range_problems)),
            }
        )
    return findings
