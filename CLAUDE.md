# Repo Cartographer — operating rules

This project indexes and partitions a large codebase into vertical migration
slices. These rules bind every session and subagent.

## The index is the map — the tree is off-limits
- Never walk the source tree or open files to "understand the repo". Query
  `python -m cartographer.cli --db .cartographer/index.db <cmd>`.
- Open a source file only with a specific, index-derived reason (verify a
  flagged discrepancy, read a seam's writing code path, cite evidence for a
  behavior line).
- The CLI returns bounded results on purpose. If a query result feels
  insufficient, narrow the question — do not fall back to browsing.

## Determinism boundary
- Layers 0–3 (inventory, symbols, graph, entry points) are produced by code.
  If the extraction is wrong, fix the extractor and re-run; never patch index
  contents by hand or in prose.
- Layer 5 (annotations) is the only LLM-produced layer. It is advisory,
  schema-validated, and cached by content hash. Scope, ownership, and
  dependencies never come from annotations.

## Partition discipline
- Partitions are computed by `partition`, reviewed by agents, approved by
  humans. Manifests are never hand-edited except the `behavioral_inventory`
  and `open_questions` fields, which agents fill per schema.
- No slice with entries in `seam_decisions_required` and no approved decision
  file in `.cartographer/seams/` may move to `in_migration`.
- Any reindex reporting `drifted_slices` invalidates those slices' approval.
  In-migration drift is reported to the human immediately.

## Evidence, not assertion
- Every behavioral claim cites `file:line`. Uncitable inferences go to
  `open_questions`, never into the inventory as fact.
- Slice status changes append to `state/partition_state.json` with timestamp
  and actor. Completion claims without recorded evidence are invalid.

## Workflow commands
- `/carto-index <repo>` — build + audit the index
- `/carto-partition` — compute + review the partition
- `/carto-validate` — gate readiness per slice
- `/carto-slice <id>` — just-in-time prep of one slice for migration
- `/carto-status` — where everything stands
