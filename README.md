# Cabin

**An autonomous character life-simulation engine where the LLM is not the referee.**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/longland996/cabin-engine)](https://github.com/longland996/cabin-engine/releases)

Cabin runs a fictional character's life on its own clock. Days are divided into
segments — commute, work, meals, leisure, sleep — and the character lives
through them whether or not anyone is watching. User messages are
*perturbations* injected into that life, not turns in a chat. The language
model derives what each character intends and how a scene reads; a
deterministic program decides what actually happens, by how much, and what it
costs. Every number in the simulation is computed by code, seeded, and
auditable after the fact.

> **Adult-oriented by design.** Cabin is built for adult-oriented (18+),
> long-arc relationship narrative — the kind of slow-burn story where intimacy,
> trust, embarrassment, and obligation accumulate over weeks of simulated life
> rather than resetting every session. The engine ships **content-free**: this
> repository contains no explicit content. All concrete characters, scenes,
> and narrative material live in user-supplied *content packs* (see below).
> The included demo pack is entirely synthetic and non-explicit.

---

## Why: the LLM-as-referee problem

Most LLM roleplay setups ask one model to do everything at once: play the
character, play everyone else, decide whether an attempt succeeds, invent the
consequences, and remember the numbers. That collapses in predictable ways:

- **Persona drift.** Asked to both resist and narrate, the model negotiates
  with itself. Characters soften, forget boundaries, or flip attitudes to
  please the immediate prompt.
- **Invented numbers.** "Trust: 73" appears because it sounds right, then
  becomes 40, then 85. Nothing anchors state; nothing can be checked.
- **Negotiated outcomes.** Whether a scene escalates is settled by rhetoric —
  whoever writes the most persuasive paragraph wins. There is no dice roll to
  lose, so there is no tension to win.
- **No memory of cost.** Embarrassment, fatigue, obligation, and desire don't
  accumulate, because nobody is keeping the ledger.

Cabin's answer is a strict separation of powers:

| Role | Who | Decides |
|---|---|---|
| **Cabin** (one LLM seat per character) | LLM | Intent and narration only, derived from facts the character can perceive |
| **Referee** | Deterministic program | Ignition, presence, contest outcomes, progression, all parameter movement |
| **Operator / director** | Human (or orchestrating agent) | Supplies content and variables; never overrides computed results |

The model writes *how it feels*. The program decides *what happened*.

---

## Architecture in one pass

```
fact-strip input ──▶ cabin derivation ──▶ deterministic adjudication ──▶ settlement
   (perceived facts     (intent +            (ignition dice, cast draws,     (program computes
    only)                narration)           contests, ABC coordinates)      every parameter)
```

1. **Fact-strip input.** For each segment, the engine assembles a *fact strip*:
   only the facts a character can actually perceive — where they are, who is
   present, what just happened to them. No omniscient narration, no other
   characters' hidden intentions, no parameter values. What a character
   doesn't know cannot leak into their reasoning.
2. **Cabin derivation.** Each character has a *cabin*: an LLM seat that reads
   the fact strip plus the character archive (drives, desires, methods,
   current state) and derives *intent* — what the character tries to do, and
   how they resist, deflect, or comply — plus the narration of the attempt.
   The cabin never decides outcomes and never emits numbers.
3. **Deterministic adjudication.** The program rules on everything contested:
   - **Ignition dice** — whether a scene escalates at all. Probability
     `p = 0.2 + 0.3 × libido/100`, rolled with SHA-256-seeded deterministic
     dice that anyone can recompute and verify. No ignition, no escalation —
     the segment plays out as ordinary daily life, even if an interested
     actor is present.
   - **Cast presence draws** — who is actually in the scene, drawn by program
     from the scene pool's cast table, not chosen by the narrator.
   - **Contest adjudication** — per beat, character resistance vs. actor
     pressure, resolved against anchored probabilities. The cabin argues the
     character's case through intent; the dice rule.
   - **ABC coordinates** — every beat is graded on a coordinate system:
     **A** = scene privacy (computed by program from presence, door state,
     and insider status), **B** = behavior-class cell within that A,
     **C** = subdivision rung within the cell. Progression is tracked as
     *achieved coordinates* per actor — a ratchet that records how far things
     have verifiably gone, and paves the way for the next step.
4. **Comprehensive settlement.** When a segment closes, the program computes
   all parameter movement in one pass: obedience, shame (booked only for acts
   the character perceived — see the perception gate), libido accumulation,
   pleasure stock with decay, fatigue, and progression. The operator supplies
   variables; the program calculates. Nobody hand-edits the ledger.

The dataset is plain JSON — `config.json`, `world.json`, `day.json`,
`characters/`, `seeds.json`, `abc.json`, `axis_s.json`, `axis_z.json`,
`params/`, `rules/`, `compartments/`, `records/` — so every state change is
diffable, greppable, and reviewable in version control.

---

## Quickstart

```bash
git clone https://github.com/longland996/cabin-engine.git cabin
cd cabin

# Inspect the synthetic demo world (no LLM required)
python3 engine.py status examples/demo
python3 engine.py verify examples/demo

# Run the test suite
python3 -m unittest discover -s tests
```

The demo pack under `examples/` is a miniature synthetic world — placeholder
characters (`CHAR-001`, `CHAR-002`, …), daily-life scene pools, and an
abstracted progression ladder — that runs out of the box so you can see the
segment lifecycle before authoring your own content.

Typical operator loop:

```bash
python3 engine.py segment open <datadir> <segment.json>
python3 engine.py seed screen <datadir>
python3 engine.py assemble <datadir> <character-id> <grain>
python3 engine.py freeze <datadir> <character-id> <grain> <intent.json>
python3 engine.py segment close <datadir> <closing.json>
python3 engine.py verify <datadir>
```

Other commands include `init`, `new-save`, `seed screen` / `seed select`,
`roll`, `replan`, `perturb`, `params`, `cast draw`, `abc show`, `behavior`,
`clothing`, `cabin` (lock management), and `dialogue`. Run
`python3 engine.py --help` for the full surface. See
[docs/USAGE.md](docs/USAGE.md) for the operator workflow and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the adjudication model.

---

## Content packs: code ships empty, content drops in

The engine contains no characters, no scenes, and no story. Everything
concrete lives in a **content pack**: a dataset directory of JSON files that
you drop into place. Re-applying a pack requires **zero code edits** — point
the CLI at the directory and run.

Content is keyed by numbered placeholders, so packs stay portable and the
engine never hardcodes identity:

| Prefix | What it names | Example |
|---|---|---|
| `CHAR-###` | Characters and their archives | `CHAR-001` |
| `POOL-###` | Scene pools (commute, workplace, home, …) | `POOL-003` |
| `TABLE-###` | Parameter and probability tables | `TABLE-002` |
| `RULE-###` | Rule definitions and templates | `RULE-007` |

A pack supplies: character archives (drives, desires, methods, facts, current
state), scene pools with cast tables and entry points, the ABC behavior table,
parameter tables (rates, anchors, caps), and the prompt templates the cabins
read. The engine supplies the clock, the dice, the contests, the coordinates,
and the ledger.

This separation is the point. You can publish, share, or version a pack
independently of the engine; you can run several worlds side by side; and the
engine's test suite runs entirely on synthetic fixtures.

---

## How Cabin compares

| | Cabin | SillyTavern | AI Town / Generative Agents | Character-card roleplay |
|---|---|---|---|---|
| Form | Headless simulation engine + CLI | Chat frontend | Research demo / sandbox town | Prompt card + chat UI |
| Who decides outcomes | Deterministic program (seeded dice, contests) | The model | The model (LLM-planned actions) | The model |
| Character autonomy | Life runs on its own clock; user perturbs | Waits for user turns | Agents act autonomously in a shared space | Waits for user turns |
| Persistent state | Parameter ledger, achieved coordinates, JSON dataset | Chat history + lorebooks | Memory streams, reflections | Chat history |
| Adjudication | Ignition, presence draws, per-beat contests, ABC grading | None — narration is outcome | None — plans are executed as written | None |
| Auditability | Every roll recomputable (`verify`), state diffable | Transcript only | Logs / memory inspection | Transcript only |
| Content model | Content packs, code/content separated | Cards + lorebooks | Hardcoded demo world | Single character card |

To be fair to the neighbors: SillyTavern is an excellent, mature chat
frontend with unmatched model/extension support — Cabin is not a frontend at
all, and many people will drive Cabin *from* a chat UI. AI Town and
Generative Agents pioneered believable autonomous agents with memory streams;
Cabin borrows the autonomy ambition but replaces free-form planning with
adjudicated mechanics, because its stories hinge on contested outcomes and
accumulated cost. Character cards remain the fastest way to start a
conversation; Cabin is for when you want a life that keeps its own books.

---

## Design commitments

- **Autonomous loss-cutting.** Every character derives how to complete what
  the situation demands at minimum cost to themselves. Resistance is not a
  wall the author pre-builds; it is behavior the cabin derives from the
  character's drives in the moment.
- **No pre-set walls.** Archives carry drives, desires, methods, facts, and
  current state — never defensive limits. If a character judges something can
  be done, they try; the program decides whether it works.
- **Outcome axis ≠ texture axis.** How far a scene goes is adjudicated;
  how it feels — struggle, hesitation, tone — is narrated. The two never
  substitute for each other.
- **Unperceived acts book no shame.** Parameters move only through the
  perception gate: what a character never noticed does not enter their
  ledger.
- **Verify everything.** Deterministic rolls are recomputed on demand. If the
  ledger and the dice disagree, `verify` says so.

---

## Changelog

Current version: **0.2.0** (2026-12-24). See [CHANGELOG.md](CHANGELOG.md)
for release notes.

## License

MIT — see [LICENSE](LICENSE). Copyright © 2026 longland996.
