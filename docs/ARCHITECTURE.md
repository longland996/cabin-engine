# Cabin — Architecture

Cabin is a deterministic adjudication engine wrapped around LLM derivation.
This document describes the pipeline, the adjudication model, the parameter
system, and the dataset layout. For operator workflow and authoring guidance,
see [USAGE.md](USAGE.md).

The one-sentence version: **the LLM derives intent and narration from
perceived facts; the program decides outcomes and computes every number.**

---

## 1. Pipeline

Each segment of the day axis runs through four stages:

```
┌────────────────┐   ┌────────────────┐   ┌─────────────────────┐   ┌────────────────┐
│ fact-strip     │──▶│ cabin          │──▶│ deterministic       │──▶│ settlement     │
│ input          │   │ derivation     │   │ adjudication        │   │                │
└────────────────┘   └────────────────┘   └─────────────────────┘   └────────────────┘
 perceived facts      intent +            ignition, presence,       program computes
 only                 narration           contests, ABC grading     all parameters
```

### 1.1 Fact-strip input

For each character in the segment, the engine assembles a **fact strip**: the
facts that character can perceive. Location, present company (as perceived —
a stranger is a stranger, not a name and a motive), physical state, recent
perceived events, messages received. Deliberately excluded:

- other characters' intentions, plans, or archives;
- parameter values (the character feels tired; they do not know fatigue = 62);
- coordinates, ceilings, ignition state, or any director-level information;
- events the character did not perceive.

The strip is the *only* situational input to derivation. This is the
encapsulation boundary that makes cabin behavior honest: a character cannot
react to what they cannot know, because the information physically is not in
their input.

### 1.2 Cabin derivation

Each character has a **cabin**: an LLM seat, persistent across the
simulation, that receives the fact strip plus the character archive (drives,
desires, methods, facts, current state) and returns a structured derivation:

- **intent** — what the character attempts this beat;
- **method** — how they pursue or resist (their loss-cutting strategy:
  deflect, delay, redirect, concede small to protect large);
- **narration** — the texture of the attempt: tone, hesitation, struggle.

The output schema contains **no numeric fields and no outcome claims**. A
cabin can write "she pulls away and changes the subject"; it cannot write
"she escapes" — whether the pull-away works is a contest, decided next stage.
Derivations are **frozen** before adjudication; the frozen record is what
settlement reads, so post-hoc editing of intent is structurally impossible.

### 1.3 Deterministic adjudication

The program rules on everything contested, in a fixed order:

1. **Ignition** — does this segment escalate at all? (§2)
2. **Cast / presence draws** — who is actually here? (§3)
3. **Entry selection** — if ignited, which entry point and which actor,
   dice-picked from the pool (§2.2).
4. **Per-beat contests** — resistance vs. pressure, beat by beat (§4).
5. **ABC grading** — each beat's coordinate (§5).

### 1.4 Settlement

At segment close, the program computes **all** parameter movement in one
comprehensive pass from the adjudicated record: obedience, shame, libido,
pleasure stock, fatigue, achieved coordinates, insider conversions, and any
pack-defined tracks. The operator supplies variables (attempted actions,
perception flags); the program calculates. There is no supported path for
hand-editing results — the ledger is a function of the record, and `verify`
recomputes it.

---

## 2. Ignition model

Ignition is the master switch for escalation. An eligible segment ignites
with probability

```
p = 0.2 + 0.3 × libido / 100
```

where `libido` is the protagonist's current accumulated value (0–100). At
rest, roughly one eligible segment in five ignites; fully accumulated, one
in two.

Properties that matter:

- **No ignition, no escalation.** If the roll fails, the segment is daily
  life — even if a would-be actor is present and interested. Presence is not
  escalation; the dice decide whether today is that kind of day.
- **Deterministic rolls.** Every roll is SHA-256-seeded from stable inputs
  (dataset identity, day, segment, roll purpose). The same world state always
  produces the same roll, and `verify` recomputes each one from scratch.
  There is no re-rolling: the seed is the history.
- **Self-correcting pacing.** Quiet days accumulate libido, which raises p,
  which ends the quiet stretch. The system breathes without operator
  intervention.
- **One formula, all pools.** Pools differ in cast, entries, and caps — not
  in ignition probability. Whether a scene escalates is a property of the
  character's state, not of the location's genre.

### 2.1 Eligibility

Not every segment can ignite: the pool must define entry points, an actor
must be drawable, and pack rules may gate specific pools (time of day,
prerequisite coordinates). Ineligible segments skip the roll entirely and
play as daily life.

### 2.2 Entry and actor selection

On ignition, the program dice-picks the **entry point** (an ABC coordinate
from the pool's entry table) and the **actor** from the drawn cast, weighted
by the pool's tables. The cabin does not choose how a scene begins; it
derives how the character responds to the beginning the dice selected.

---

## 3. Cast and presence draws

Presence is drawn by program from the pool's cast table at segment open:

- Each cast member has a draw probability; the draw is deterministic-seeded
  like every other roll.
- **Roster at open.** The drawn roster is fixed for the segment. Characters
  do not enter or leave because narration would prefer it; entry points and
  exits are themselves drawn or ruled.
- **Executors vs. light presences.** Drawn characters who can act
  (*executors*) require full archives and participate in contests. *Light
  presences* — background figures, mentioned names — need only stubs and
  cannot act until promoted and archived.
- **Absence is information.** A character who was *not* drawn is absent, and
  the engine stamps that absence into the record, so narration cannot
  accidentally write them into the scene and later derivations cannot
  remember them being there.

Multi-actor scenes compose per-actor contest groups; simultaneous actions
are adjudicated as parallel contests against the same beat state, not
serialized into a queue the narrator can game.

---

## 4. Contest adjudication

Escalation proceeds in **beats**. Each beat, an actor presses toward a target
coordinate and the character resists with the method their cabin derived. The
program resolves the beat as a contest:

```
contest_value = anchor(position) + modifiers(state, history, method class)
outcome       = deterministic_roll() < contest_value   →   advance / hold / repel
```

- **Anchored probabilities.** Positional strength maps to fixed anchors in
  the parameter tables — a strong position, an even position, and a weak
  position each have a defined success probability. Anchors keep contests
  legible: authors tune three numbers, not a formula zoo.
- **Modifiers are program-computed** from state: achieved coordinates,
  fatigue, obedience stock, privacy (A), audience, prior paving. The cabin's
  chosen method selects a *class* of resistance; the tables price the class.
  Eloquence is not a modifier.
- **One contest per actor per beat.** An actor presses once; the result
  stands for that beat. Repeated pressing is next beat's business, at next
  beat's prices.
- **Form vs. degree.** The contest decides *degree* — how far the beat
  lands. The *form* it takes is narration. A passed contest at a given rung
  is a passed contest regardless of how the cabin textures it, and a failed
  one cannot be narrated into a success.

The landed extent of a beat is computed by the engine from the contest
result and the coordinate ladders — mechanisms compete inside the program,
and the cabin narrates the outcome it is handed, with full texture: struggle
does not vanish because a roll passed.

---

## 5. ABC coordinates

Every beat is graded on three coordinates. The system exists to make
"how far did it go" a precise, comparable, auditable statement instead of a
vibe.

### 5.1 A — scene privacy (program-computed)

A is computed per beat from the situation, never assigned by author or
cabin:

- **presence** — who is here, and their relationship to the character;
- **door state** — open, closed, locked;
- **insider status** — whether a present actor has previously crossed the
  pack-defined insider threshold with the character (permanent once earned;
  converts at segment end, not mid-beat);
- **outsider density** — how many uninvolved people could perceive.

Roughly: **A1** private, **A2** semi-private (few or insider-only
witnesses), **A3** public (outsider density above the table threshold). The
exact computation is table-driven, but the principle is fixed: privacy is a
fact about the scene, and facts are the program's department.

### 5.2 B — behavior class (per-A cells)

Within each A, behavior is divided into ordered class cells (`B0`, `B1`, …),
defined by the content pack with neutral labels. Each A has its own B ladder,
because the same behavior class means different things — and costs different
amounts — at different privacy levels. Direction and intensity are graded
per-A: a beat's B is only meaningful together with its A.

### 5.3 C — subdivision ladder

Within a B cell, a C ladder subdivides the behavior class into rungs from
first approach to complete form. C is the granularity at which progression
actually moves: contests advance rungs, paving accumulates toward the next
rung, and "almost" is a representable state.

### 5.4 Achieved coordinates and paving

For each actor, the engine records **achieved coordinates**: the highest
coordinate verifiably reached, as a ratchet.

- **Ratchet.** Achieved coordinates never decrease. What has happened has
  happened; future scenes start from the record, not from a renegotiation.
- **Cross-A interoperability.** Achieved progress is tagged by behavior
  class, so progress earned at one privacy level counts — at table-defined
  rates — at another. Private progress makes public scenes start further
  along, which is exactly the pressure the fiction wants.
- **Paving.** Partial progress toward the next rung accumulates across
  beats and segments. A beat that doesn't quite pass still paves; enough
  paving and the next contest starts from a stronger position. Paving is how
  the system represents wearing-down without a separate "wearing-down" stat.
- **Initial pool caps.** A pool's first ignition caps how far progression
  may climb there, then the cap rises independently. New settings start
  shallow even for experienced pairs.

---

## 6. Parameter system

Parameters divide into two kinds, and confusing them is the root of most
tuning errors:

- **Stocks** — accumulated quantities that persist and decay or discharge:
  obedience, shame, libido, pleasure stock, fatigue. Stocks are the ledger;
  they are what settlement moves.
- **Trajectory quantities** — rates and tendencies that shape how stocks
  move: accumulation rates, sensitivity, decay constants, multipliers.
  Trajectory quantities live in tables and change rarely, by author decision,
  not by scene outcome.

Core stocks:

| Parameter | Moves when | Notes |
|---|---|---|
| Obedience | Contests pass under pressure; coerced outcomes take the segment's highest tier only (no stacking) | Per-actor; gates pack-defined stages |
| Shame | Perceived beats, weighted by A and audience | **Perception gate**: unperceived acts book nothing |
| Libido | Accumulates daily (booked prorated by segment); discharges on release | Drives ignition probability |
| Pleasure stock | Rises during beats; decays per minute afterward | Decay is program-computed, never narrated away |
| Fatigue | Activity and segment length; recovers in sleep | Modifies contest anchors |

Settlement rules that hold across all parameters:

- **Comprehensive settlement.** All movement is computed in one pass at
  segment close from the adjudicated record. No parameter moves mid-narration.
- **Perception gate.** A parameter that represents the character's inner
  state moves only for events the character perceived. The ledger is the
  character's experienced history, not the omniscient one.
- **No stacking of coerced gains.** Within a segment, a coerced-outcome
  parameter takes the highest tier reached, once — not the sum of every
  beat. Pressure is priced by its peak, not its duration.
- **Multipliers are uncapped but table-defined.** Shame and tension
  multipliers come from tables; the program applies them exactly, including
  when the result is large. Caps, where wanted, are explicit table entries —
  never silent clamps in code.

Pack-defined tracks (development tracks, stimulus channels, additional axes)
plug into the same settlement pass: the pack declares the track, its
triggers, and its rates; the engine computes movement with the same
perception and audit rules.

---

## 7. Cabin encapsulation and the dialogue channel

### 7.1 Encapsulation

A cabin is sealed at generation: the derivation for a segment is produced
from the fact strip and archive as they stood, frozen, and only then
adjudicated. While a cabin is generating, it holds a **lock** (`cabin`
command) so the same character is never derived concurrently by two
processes or for two purposes. Lock conflicts queue; they never merge.

The cabin's memory is **perceived-fact prose**: after each segment, what the
character perceived is rendered into a first-person prose record (the
skeleton memory) that future derivations read. It is never compressed into
director summaries, because compression is where perceived facts quietly
become omniscient ones. Alongside it, a **self-knowledge** section —
identity, job, household, relationship positioning, extracted from the
archive by program — guarantees the cabin always knows what the character
necessarily knows about themselves, without the operator re-typing it into
every pack.

### 7.2 Dialogue channel

User messages reach the character through a channel, not a chat turn:

1. The message registers as a perturbation (dialogue, appointment, task,
   invitation).
2. When the character's life reaches a point of reading it, the cabin
   derives a reply from perceived facts — the message, the skeleton memory,
   self-knowledge, current situation. The reply is the cabin's, verbatim;
   the channel never authors, paraphrases, or ghostwrites.
3. The exchange is recorded (`dialogue` command) into memory. It moves
   parameters only if it later produces concrete behavior in a segment.

If the cabin is encapsulated (mid-segment), the user gets a neutral status
notice and the message queues. The character is busy living; that is the
simulation working as intended.

---

## 8. Verify and audit

Determinism is only useful if checked. `verify` recomputes, from the dataset
alone:

- every ignition roll, cast draw, entry pick, and contest roll
  (SHA-256-seeded; recomputation must match the record exactly);
- achieved coordinates against the beat record;
- parameter stocks against settlement inputs;
- structural invariants (roster fixed at open, archives before activation,
  perception-gate compliance).

A clean `verify` means the world's history is exactly the history its dice
and tables imply. A failure names the segment and the discrepancy. Because
the dataset is plain JSON, the whole audit trail also diffs cleanly in
version control: every day of simulated life is a reviewable commit.

---

## 9. Dataset layout

```
<datadir>/
├── config.json         # identity + opaque pack vocabulary/tables
├── world.json          # clock and character state summaries
├── day.json            # current day axis: segments, states, rosters
├── characters/         # CHAR-### archives
├── seeds.json          # POOL-### scene pools and entries
├── abc.json            # TABLE-### ABC coordinate table
├── axis_s.json         # TABLE-### axis S table (optional)
├── axis_z.json         # TABLE-### axis Z table (optional)
├── params/             # engine-owned parameter stocks and ledgers
├── rules/preamble.txt  # RULE-### operator preamble
├── templates.json      # RULE-### template-note overrides (optional)
├── compartments/       # sealed per-cabin memory
└── records/            # typed record store
```

Content and state share the tree by design: a content pack *is* a dataset
with fresh state, and a save is the same dataset after life has happened to
it. Copying a directory copies a world. Dropping a pack into place
re-applies it with no code edits, because the engine reads identity,
tables, and templates from the dataset — never from constants in code.

### CLI surface

```
python3 engine.py <command> <datadir> [options]

  init / new-save        create a dataset / branch a save
  segment open|close     run the day axis
  seed screen|select     scene entry selection
  assemble               build cabin fact-strip packs
  freeze                 freeze derived intents
  roll                   inspect a deterministic roll
  status                 world state summary
  verify                 recompute rolls, audit the ledger
  replan                 adjust the remaining day axis
  perturb                inject a user perturbation
  params                 inspect parameter values
  cast draw              inspect presence draws
  abc show               achieved coordinates per actor
  behavior / clothing    state inspection
  cabin                  cabin lock management
  dialogue               record user–character exchanges
```

---

## 10. What the engine deliberately does not do

- **No frontend.** Cabin is headless. Drive it from a chat UI, a script, or
  an orchestrating agent; presentation is your layer.
- **No content.** No characters, scenes, or story ship with the engine.
  Packs are user-supplied; the demo pack is synthetic.
- **No outcome negotiation.** There is no API to override a roll, soften a
  settlement, or edit achieved coordinates. Fork the dataset if you must —
  the fork will at least be honest in the diff.
