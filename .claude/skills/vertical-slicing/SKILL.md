---
name: vertical-slicing
description: Partition an indexed codebase into vertical migration slices anchored on entry points, with shared-kernel extraction, data-seam detection, sizing against context budgets, and dependency-ordered manifests. Use this skill whenever the user wants to create slices, partition a repo, plan migration order, review a partition, resolve table-ownership seams, or generate slice manifests. Requires a fresh index from the repo-indexing skill first.
---

# Vertical slicing

A slice = a set of observable behaviors (entry points) plus everything needed
to reproduce them on the new stack. The partitioner computes it; humans and
review agents judge it. Never hand-craft a partition in prose.

## Hard rules

1. **Index freshness gate.** Before partitioning, run `reindex` — if anything
   changed, the partition must be recomputed, never patched by hand.
2. **The manifest is the agent's world.** Migration agents get scope from the
   manifest, never decide it. Manifests validate against
   `schemas/slice-manifest.schema.json`.
3. **No slice with open seams enters migration.** Every table in
   `seam_decisions_required` needs a recorded decision file
   (`schemas/seam-decision.schema.json`) approved by a human first.
4. **Behavioral inventory is just-in-time.** The partition carries structural
   footprint only; per-entry-point behavior documentation is generated when
   the slice enters the pipeline, right before it's consumed and verified.

## Workflow

### 1. Partition
```bash
python -m cartographer.cli --db .cartographer/index.db partition \
  --out .cartographer --kernel-threshold 0.30 --sim-threshold 0.35 --budget 60000
```
Outputs: `slices/slice-NNN.manifest.json`, `partition_summary.json`,
`validation_report.json`. slice-000 is always the shared kernel (foundation).

### 2. Validate coverage and overlap
`validation_report.json` must show zero orphans (every file is in a slice, the
kernel, or the confirmed-dead list) and near-zero overlap pairs. Orphans that
aren't dead code mean the entry-point map has holes — go back to the
repo-indexing skill, step 2.

### 3. Review the partition (spawn `partition-reviewer` agent)
The reviewer checks each slice for domain coherence (do the entry points
belong together semantically?), suspicious kernels (a kernel above ~10% of
repo LOC usually means sim/kernel thresholds need tuning), and split/merge
advisories from sizing. It proposes threshold changes and re-runs — it never
edits manifests directly.

### 4. Resolve seams (spawn `seam-analyst` agent per seam)
For each table in `partition_summary.json.seams`, the analyst gathers the
writing code paths (via `refs` and reading only the flagged files), lays out
the three options — single-owner + API, shared-db transition, merge slices —
with evidence, and drafts a seam-decision file. **A human approves every seam
decision.** Store approved decisions in `.cartographer/seams/`.

### 5. Human approval gate
Present: partition summary, kernel size, slice count and ordering, seam
decisions, dead-code queue. On approval, mark slices `approved` and hand the
ordered manifest list to the migration orchestrator (feature-factory /
migration-kit side). Record the approval in `state/partition_state.json`.

### 6. Guard against drift
On every `reindex`, any `drifted_slices` that are approved or in migration
get status reset to `proposed` and are re-reviewed. Hashes in the manifest
are the anchor — the migration gate must verify them before accepting
evidence.

## Tuning guide
- Kernel too big → raise `--kernel-threshold` or increase `pkg_depth` in
  `extract_kernel` (finer package granularity).
- One giant slice → raise `--sim-threshold` (clusters merge less eagerly).
- Slice dust (hundreds of tiny slices) → lower `--sim-threshold`.
- `sizing_advisory: split` → split along sub-entry-point groups inside the
  cluster (e.g. admin routes vs public routes) while keeping every
  `tables_owned` entry inside exactly one of the parts.
