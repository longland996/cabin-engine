# Changelog

## 0.2.0 — 2026-12-24

Pack extraction and generation-robustness update. Derivation and
direction packs are now extracted per recipient instead of dumped
whole, and segment re-planning cleans up after itself.

### Added

- **Refusal log** (`engine.py refusal log|list`): append-only JSONL
  trace of executor refusals, timeouts, and passes (segment, step,
  channel, attempt order, files read), with a summary of counts and
  refusal rate. Ledger only — it never enters verify findings or
  any gate.
- **Precedent summary** in the direction-input pack: the precedent
  index is sliced to the rows relevant to the segment (participant
  or scene intersection, most recent 40, chronological), and a
  `precedent_summary` block reports the full row count and the
  adopted-tier distribution over the whole index.

### Changed

- **Derivation-pack extraction**: the protagonist's pack no longer
  carries director material (tendency options, progression, abc
  table, axis tables, gate trace). An actor's pack carries only his
  own progression row, his direction-column abc slice (achieved B
  to ceiling B, rungs truncated at the column target), and his
  axis rung slice — no axis section at all without a ceiling. The
  pushed-response gate trace moved validation-side to
  `work/<seg>/package_refs/`; the freeze gate and the
  pushed-record audit read it from there (stock packs with the
  trace inline stay readable).
- **Direction-pack extraction**: the abc section is sliced to the
  fired entry's columns and B cap (daily direction gets B0 cells
  only; a user-task segment keeps the whole table), axis rung
  lists are sliced to what the fired entry can reach, and the
  protagonist compartment record is excerpted without its
  narrative digest while the checksum still binds the full record.
  Pack keys are ordered static-first for prefix-cache reuse.
- **Perturbation rewalk**: a roster-changing rescript may now
  regress a segment from the pre-scripted stages (screened /
  directed / beaten), not only from scripted; a rescript with no
  substantive change at those stages is refused. Rewalk cleanup
  also deletes stale stimulus/compute products and an emptied
  beats file, so close-time booking cannot read facts for a scene
  that no longer exists.
- **Daily-segment settlement guards**: a `multi_daily` segment
  books no stimulus or shame events even if a stimulus document
  survives from a pre-rewalk escalated incarnation (settlement
  reads, beat-record audit, and progression backfill all agree).

## 0.1.0 — 2026-12-22

Initial release: deterministic adjudication engine (ignition dice,
cast draws, contest/paving, ABC coordinate ladders, opaque
content-pack-configured channels/tracks/axes), cabin derivation
packs with blind freeze, settlement ledgers with verify
recomputation, synthetic demo content pack, usage and architecture
docs. MIT license.
