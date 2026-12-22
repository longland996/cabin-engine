# Cabin — Usage Rules & Recommendations

This document is the operator's manual: how to author a content pack, how to
run a simulation day to day, how to tune the parameters, and the design
philosophy that makes the mechanics work. For the adjudication model itself,
see [ARCHITECTURE.md](ARCHITECTURE.md).

A note on roles before anything else. Running Cabin involves three distinct
jobs, and most failures come from mixing them up:

- **Author** — writes the content pack (characters, pools, tables, templates).
- **Operator / director** — runs the clock, assembles cabin packs, freezes
  intents, closes segments. Supplies variables; never overrides results.
- **Cabin** — the per-character LLM seat. Derives intent and narration from
  perceived facts. Never decides outcomes, never emits numbers.

If you are all three (the usual case), keep the hats separate anyway. The
engine's guarantees only hold while the referee stays a program.

---

## 1. Authoring a content pack

A content pack is a dataset directory of plain JSON. The engine ships
content-free; the pack supplies everything concrete, keyed by numbered
placeholders so the engine never hardcodes identity:

| Prefix | Names | Lives in |
|---|---|---|
| `CHAR-###` | Characters | `characters/` |
| `POOL-###` | Scene pools | `seeds.json` |
| `TABLE-###` | Parameter / probability tables | `config.json`, `abc.json`, `axis_s.json`, `axis_z.json` |
| `RULE-###` | Rule definitions, templates | `rules/preamble.txt`, `templates.json` |

Dropping a pack into place re-applies it with no code edits: point any CLI
command at the directory. Start from the synthetic demo in `examples/` and
replace pieces incrementally — it is a working miniature of every structure
described below.

### 1.1 Characters (`CHAR-###`)

A character archive carries **drives, desires, methods, facts, and current
state** — at coarse grain. What the character wants, what they habitually do
to get it, what is true about their life (job, household, relationships,
schedule anchors), and where they currently stand.

Rules that matter:

- **No defensive content.** Do not write limits, refusals, or self-protective
  walls into an archive ("would never…", "always refuses…"). Resistance must
  be *derived* by the cabin from drives in the situation, not pre-declared.
  An archive full of walls produces a character who cannot be surprised —
  and cannot lose, which kills the simulation. If a boundary is real, it will
  emerge from the character's drives and the contest anchors; if it never
  emerges, it was decoration.
- **Coarse grain.** Archives are read on every derivation. Write the load-
  bearing facts, not a biography. Detail belongs in records the character
  actually perceives (see the skeleton/prose memory in ARCHITECTURE.md).
- **Methods, not scripts.** Describe how the character typically pursues
  goals and deflects pressure ("changes the subject", "appeals to
  professionalism", "goes quiet and complies outwardly"). The cabin combines
  methods with the situation; you are supplying a repertoire, not dialogue.
- **Archive before activation.** A character must be fully archived before
  they can be drawn into a scene. Light presences (a name mentioned, a figure
  in the background) need only a stub; anyone who can act needs a full
  archive first.

### 1.2 Scene pools (`POOL-###`)

A pool is a recurring situation type: the commute, the workplace, the gym,
home in the evening, sleep. Each pool defines:

- **When it can occur** — which segments of the day axis it hangs on.
- **Cast table** — who may be present, with draw probabilities. Presence is
  drawn by the program at segment open; the roster is fixed at open and not
  amended afterward.
- **Entry points** — the ways an escalated scene can begin in this pool,
  each expressed as ABC coordinates (see §1.3). When ignition fires, the
  program dice-picks the entry and the actor.
- **Initial caps** — how far progression may go the first time this pool
  ignites, so a new setting doesn't inherit the full depth of an established
  one. Caps rise independently thereafter.

Design pools around *privacy geometry*, not plot. The interesting variable is
who can see, who can interrupt, and what the character can plausibly do about
it. A pool with a locked door and one insider plays completely differently
from a crowded public pool, and the ABC system prices that automatically.

### 1.3 The ABC table

Every beat of an escalated scene is graded on three coordinates:

- **A — scene privacy**, computed by the program per beat from presence,
  door state, and insider status (an *insider* is someone who has already
  crossed a defined threshold with the character; insider status is permanent
  once earned). You do not assign A; you design the situations A is computed
  from.
- **B — behavior class**, a cell within the current A. Each A level has its
  own B ladder, because what is possible — and what it means — depends on
  privacy. Define B cells as behavior *classes* with neutral labels
  (`B0`, `B1`, … style), ordered by intensity.
- **C — subdivision rung** within a B cell, a ladder from first contact with
  that behavior class up to its complete form. C is where gradualism lives:
  progression climbs rungs, it does not teleport.

Authoring guidance: keep B ladders comparable across A levels (same behavior
class, different privacy), because achieved coordinates are interoperable
across A via behavior-class tags — progress made in private counts, at a
discount the tables define, when the scene is public. Write C ladders with
more rungs than you think you need; pacing problems are almost always
ladder-resolution problems.

### 1.4 Parameter tables (`TABLE-###`)

Tables hold every number the program computes with: ignition coefficients,
contest anchors, shame weights, libido accumulation rates, pleasure decay,
fatigue costs, progression increments, caps. Conventions that pay off:

- **Full parameter names**, no abbreviations. Tables are read by humans
  during tuning; `shame_weight_perceived` beats `swp`.
- **Every formula states which parameter it moves.** A table entry should
  make its downstream effect obvious without reading engine code.
- **One table, one concern.** Ignition in one, contest anchors in another,
  settlement rates in a third. Tuning sessions touch one concern at a time.

### 1.5 Templates (`RULE-###`)

Templates are the prompt skeletons the cabins read: how a fact strip is
presented, what a derivation must return (intent, resistance method,
narration), what is forbidden in output (numbers, outcome claims, knowledge
the character doesn't have). The engine ships a generic skeleton; packs
override wording, tone, and language. Two hard rules regardless of wording:

1. **The cabin output schema has no numeric fields.** If a template asks for
   a number, the model will invent one, and invented numbers are the disease
   Cabin exists to cure.
2. **Fact strips contain perceived facts only.** No other characters'
   intentions, no coordinates, no parameter values, no director notes. If it
   isn't perceivable, it isn't in the strip.

### 1.6 Dataset config (`config.json`)

Identity and opaque vocabulary live in `config.json`, never in code:
`protagonist_id`, `layer_characters`, `seeded_insiders`, `never_insider`,
`stage_gated_actors`, `pool_main_a`, `pool_scene_classes`,
`scene_coordinate_pools`, `capped_pools`, `invite_landing_b`,
`promotion_rules`, `hard_node_time`, `stimulus_rates`, `deep_kinds`,
`sensitivity`, `channel_groups`, `internal_channels`,
`physical_channels`, `subject_forms`, `peak_booking`,
`shame_act_values`, `shame_scene_factors`, `exposure_sites`,
`exposure_acts`, `phenomena`, `skeleton_words`, `development_track`,
`scene_classes`, `activity_scenes`, `encounter_pools`,
`state_inventory`, `non_intimate_states`, `schedule_phrases`,
`clothing_layers`, and `inner_layers`. Channels, tracks, axes, and
ladders are opaque pack structures: count, names, curves, and rung
labels come from the pack, and the engine knows only their shape.
The demo pack's ladder stops at hand-holding / hug / kiss and does
not demonstrate any mapping beyond that.

---

## 2. Running a simulation

### 2.1 The day axis

A day is a sequence of segments (commute, work blocks, meals, leisure,
sleep, …) defined by the pack. The clock advances segment by segment; each
segment either ignites (escalates) or plays out as daily life. Quiet days are
normal and load-bearing — accumulation happens during them.

### 2.2 The operator loop

For each segment:

```bash
python3 engine.py segment open <datadir> <segment.json>
python3 engine.py seed screen <datadir>
python3 engine.py assemble <datadir> <character-id> <grain>
# → each cabin derives intent + narration (your LLM harness)
python3 engine.py freeze <datadir> <character-id> <grain> <intent.json>
python3 engine.py segment close <datadir> <closing.json>
python3 engine.py verify <datadir>
```

Key disciplines:

- **Roster at open.** Who is present is decided when the segment opens.
  Nobody walks in mid-scene because the narration would be better that way.
- **Freeze means freeze.** Once intents are frozen, adjudication runs on
  them as-is. If a derivation is bad, fix the template or the archive for
  *next* time; do not re-roll the present.
- **Settlement is comprehensive and final.** The program computes all
  parameter movement at close. The operator supplies variables (what was
  attempted, what was perceived); the arithmetic is not negotiable.
- **Verify routinely.** `verify` recomputes every deterministic roll and
  checks ledger consistency. Run it after any manual dataset edit — which
  should be rare, and never to change an outcome.

Useful supporting commands: `status` (where the world stands), `params`
`cast draw` (inspect presence draws), `seed screen` / `seed select` (scene
entry selection), `roll` (inspect a deterministic roll), `replan` (adjust the
remaining day axis after a segment runs long — by shortening or cancelling
later segments, never by blindly shifting the whole tail), `behavior` and
`clothing` (state inspection), `cabin` (lock management so a character is
never derived twice concurrently), and `dialogue` (record user–character
exchanges).

### 2.3 Perturbations: where the user fits

User messages enter as **perturbations**, not turns. A message can register
as an appointment, a task, an invitation, or simply dialogue the character
reads when their life reaches a point where they'd read it. The character
replies from their cabin, derived from perceived facts — including the
message — in their own time. The life does not pause for the user, and the
user cannot steer a scene by writing harder. That asymmetry is the product.

Dialogue enters the character's memory; it moves parameters only when it
produces concrete behavior in a segment. A persuasive message is an input to
a derivation, not a dice modifier.

### 2.4 Saves

`init` creates a fresh dataset from a pack; `new-save` branches a running
world. Because the dataset is plain JSON, version-control it. A save you can
diff is a save you can debug.

---

## 3. Parameter tuning guidance

Tune one concern at a time, run several simulated days, and read the ledger —
not the prose — to judge the change. Prose flatters; numbers confess.

### 3.1 Ignition probability

`p = 0.2 + 0.3 × libido/100` per eligible segment. At rest (libido ≈ 0) one
segment in five escalates; fully accumulated, one in two. Consequences to
expect: multi-day quiet stretches are normal at low libido, and they are
self-correcting — libido accumulates during quiet days, raising p until
something gives. If your world feels inert, raise the base term before the
slope; if it feels relentless, lower the base and let accumulation do the
work. Do not add per-pool ignition probabilities to "fix" pacing — pool
identity should shape *what* happens, not *whether*.

### 3.2 Contest anchors

Each beat is a contest: character resistance vs. actor pressure, resolved
against anchored probabilities (strong / even / weak positions map to fixed
anchor values in the tables). Anchors are the single most sensitive knob in
the system. Small movements (±5 points) compound across beats into visibly
different progression speeds. Tune anchors when scenes consistently stall at
the same rung or blow through ladders; tune ladder resolution (§1.3) when
individual steps feel too big.

### 3.3 Shame and libido rates

Shame is booked per beat through the **perception gate**: only acts the
character perceived enter the ledger, weighted by privacy (A) and audience.
Unperceived acts book nothing — there is no pending-shame account waiting for
a discovery scene. If shame saturates too fast, lower the per-beat weight
before touching the gate; the gate is structural, the weight is a rate.

Libido accumulates daily and is booked prorated by segment, so a single
segment shows a slice of the daily rate — judge accumulation over full days,
not per segment. Release events discharge it; the ignition formula turns the
balance into scene frequency. The libido curve is your pacing metronome:
steeper accumulation = shorter quiet stretches = faster arcs.

### 3.4 Progression pacing

Achieved coordinates ratchet per actor: once a rung is verifiably reached,
it is the floor for that actor's future scenes, and *paving* (partial
progress toward the next rung) carries between segments. Pace by adjusting
paving increments and initial pool caps, not by capping the ratchet — a
ratchet that can slip makes every prior scene negotiable again.

Watch for the two classic pacing failures: **stall** (contests never quite
pass the same rung — check anchors and paving) and **cascade** (one ignition
climbs the whole ladder — check per-segment progression limits and whether
C ladders have enough rungs).

---

## 4. Design philosophy

These are not flavor text. Each principle exists because violating it
produced a specific, repeatable failure.

- **Autonomous loss-cutting is the core of autonomous thinking.** The
  completion condition of a scene is not the character's to choose — ignition
  and contests see to that. But *how* the character meets the situation is
  theirs, and every derivation must minimize cost to themselves: deflect,
  delay, redirect, comply outwardly while protecting what matters, trade a
  small concession to avoid a larger one. A derivation with no loss-cutting
  is a failed derivation, whatever the prose quality. This applies to every
  character, including antagonists — they, too, take the cheapest path to
  their goal, which is what makes them believable rather than theatrical.
- **No pre-set walls.** Judgments derive from the character's logic in the
  situation. If they judge something can be done, they attempt it; the dice
  decide the rest. Walls written into standing state get deleted, not
  softened — a softened wall is still the author refereeing.
- **Archives carry drives, not defenses.** Drives, desires, methods, facts,
  current state. Coarse grain. (See §1.1.)
- **Outcome axis vs. texture axis.** How far a scene goes (outcome) is
  adjudicated by program. How it feels (texture) — struggle, hesitation,
  ambivalence, tone — is narrated by the cabin, continuously, and never
  reaches zero just because the outcome was decided. Collapsing the axes in
  either direction breaks the simulation: texture deciding outcome is
  LLM-as-referee; outcome flattening texture is a spreadsheet with dialogue.
- **Unperceived acts book no shame.** The perception gate is absolute.
  Booking "pending" consequences for things a character never noticed
  smuggles omniscient narration into the ledger.
- **Progression is actor-side.** Coordinates advance because an actor pressed
  and the contests passed, under the character's continuing resistance — not
  because the character's willingness grew. Willingness is texture; the
  ratchet is outcome.
- **Settlement is comprehensive; the desk supplies variables, the program
  calculates.** Any parameter a human can nudge by hand will eventually be
  nudged to make a scene "work", and the ledger stops meaning anything.

---

## 5. Common pitfalls

- **Asking the cabin for numbers.** "Rate your resistance 1–10" reintroduces
  invented numbers through the side door. Resistance is expressed as intent
  and method; the contest anchors price it.
- **Leaking director knowledge into fact strips.** Coordinates, ceilings,
  other characters' plans, "this scene should escalate" — any of it turns
  derivation into acting. Seal the strip; if a derivation reads wrong, the
  strip or the archive is wrong.
- **Re-rolling bad outcomes.** The first time you re-roll because a scene
  "shouldn't" have gone that way, every future roll is provisional. Fix
  inputs, accept outputs.
- **Hand-editing the ledger.** Same failure, slower. If settlement is wrong,
  the bug is in variables or tables; fix it there and let `verify` confirm.
- **Walls creeping back into archives.** After a scene goes further than the
  author expected, the temptation is to add "would never allow X" to the
  archive. That is refereeing by biography. Adjust anchors, caps, or drives
  instead.
- **Judging tuning by prose.** A beautifully written segment can sit on a
  broken ledger. Read parameter movement across days; let prose be the last
  check, not the first.
- **Over-ignition.** If every segment escalates, daily life disappears and
  with it the accumulation that makes escalation mean something. Quiet is a
  mechanic, not downtime.
- **Skipping `verify`.** Deterministic rolls are only an audit trail if
  someone audits. Run it in your loop, not after an incident.

---

## 6. Content responsibility

Cabin is designed for adult-oriented (18+), long-arc relationship narrative.
The engine and this repository contain no explicit content; content packs are
authored and supplied by their users, who are responsible for what they write
and where they run it. Keep packs you publish within the rules of wherever
you publish them, and keep all characters in your packs unambiguously adult.
