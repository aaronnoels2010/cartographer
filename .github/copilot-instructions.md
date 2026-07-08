# Repo Cartographer — operating rules (GitHub Copilot)

This project indexes and partitions a large codebase into vertical migration
slices. These rules bind every Copilot chat, agent, and coding-agent session.

## The index is the map — the tree is off-limits
- Never walk the source tree or open files to "understand the repo". Query
  `python -m cartographer.cli --db .cartographer/index.db <cmd>`
  (stats, entrypoints, refs, symbol, closure, dead, slice-context).
- Open a source file only with a specific, index-derived reason (verify a
  flagged discrepancy, read a seam's writing code path, cite evidence).
- The CLI returns bounded results on purpose. If a result feels insufficient,
  narrow the question — do not fall back to browsing.

## Determinism boundary
- Layers 0–3 (inventory, symbols, dependency graph, entry points) are
  produced by code in `cartographer/`. If extraction is wrong, fix the
  extractor (EP_PATTERNS, IMPORT_PATTERNS, LANG_BY_EXT) and re-run
  `reindex` — never patch index contents by hand or describe them in prose.
- Layer 5 (annotations) is the only LLM-produced layer: advisory,
  validated against schemas/module-annotation.schema.json, cached by
  content hash. Scope, ownership, and dependencies never come from
  annotations.

## Partition discipline
- Partitions are computed by the `partition` command and approved by humans.
  Manifests are never hand-edited except `behavioral_inventory` and
  `open_questions`, filled per schemas/slice-manifest.schema.json.
- No slice with entries in `seam_decisions_required` and no approved
  decision file in `.cartographer/seams/` may move to `in_migration`.
- Any `reindex` reporting `drifted_slices` invalidates those slices'
  approval; in-migration drift is reported to the human immediately.

## Evidence, not assertion
- Every behavioral claim cites `file:line`. Uncitable inferences go to
  `open_questions`, never into the inventory as fact.
- Slice status changes append to `state/partition_state.json` with
  timestamp and actor. Completion claims without recorded evidence are
  invalid.

## Workflows
Use the prompt files in `.github/prompts/` (`/carto-index`,
`/carto-partition`, `/carto-validate`, `/carto-slice`, `/carto-status`)
and the chat modes in `.github/chatmodes/` for the specialist roles.
Copilot has no programmatic subagents: where a Claude Code workflow spawns
an agent, here you either perform that role's checklist inline in the same
session, strictly following its chatmode file, or ask the user to switch
to that chat mode. Never skip a role's checklist because it wasn't
"spawned".
