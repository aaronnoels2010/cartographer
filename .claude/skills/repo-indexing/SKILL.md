---
name: repo-indexing
description: Build and maintain the deterministic index (layers 0-4) of a large codebase using the cartographer CLI. Use this skill whenever the user asks to index a repo, analyze codebase structure, find entry points, map dependencies, detect dead code, check what changed since last index, or prepare a repo for migration or partitioning. Always use this before any slicing or migration work — slicing without a fresh index is invalid.
---

# Repo indexing

The index is built by deterministic tooling, never by reading code with the model.
Your job is to run the layers, audit the output, and fill the gaps the heuristics miss.

## Hard rules

1. **Never walk the raw tree or open source files to "understand the repo".**
   Query the index via the CLI. Open a source file only to verify a specific
   flagged discrepancy.
2. **Layers 0-3 are code, layer 5 is you.** If the CLI's heuristics miss a
   framework (custom router, exotic job runner), the fix is to extend
   `EP_PATTERNS` in `cartographer/indexer.py` or record entrypoints via SQL —
   not to hand-enumerate them in prose.
3. **Every claim gets a confidence.** `exact` (compiler/AST-grade), `resolved`
   (unique heuristic match), `grep` (ambiguous). Downstream consumers filter
   on this.

## Workflow

### 1. Build
```bash
python -m cartographer.cli --db .cartographer/index.db index <repo-root>
python -m cartographer.cli --db .cartographer/index.db stats
```
Sanity-check stats against expectations (file count, languages, LOC). A big
mismatch means SKIP_DIRS or LANG_BY_EXT needs adjusting first.

### 2. Audit entry points (spawn `entrypoint-verifier` agent)
```bash
python -m cartographer.cli --db .cartographer/index.db entrypoints --limit 200
```
The agent samples the repo's frameworks (check dependency manifests: package.json,
pom.xml, requirements.txt, .csproj) and verifies each framework's entry style is
covered by a pattern. Missing framework → extend EP_PATTERNS, re-run
`layer3_entrypoints`. This is the highest-leverage audit: entry points are the
spine of the feature inventory.

### 3. Load runtime evidence (layer 4, if available)
Ask the user for production hit counts (per-route access logs, APM export) as a
JSON map of entrypoint name → count, then:
```bash
python -m cartographer.cli --db .cartographer/index.db load-hits hits.json
python -m cartographer.cli --db .cartographer/index.db dead --limit 100
```
Present the dead-code candidates to the user as a "confirm dead, don't migrate"
queue. Never delete or exclude without explicit human confirmation.

### 4. Annotate lazily (layer 5, spawn `module-annotator` agent)
Do NOT annotate the whole repo. Annotate a module only when its slice enters
the migration pipeline. Annotations are JSON validated against
`schemas/module-annotation.schema.json`, cached by content hash in the
`annotations` table, and are ADVISORY — partitioning decisions come from
layers 2-4.

### 5. Keep it fresh
```bash
python -m cartographer.cli --db .cartographer/index.db reindex <repo-root>
```
Reindex output lists `drifted_slices` — slices whose files changed since
partition. Report drifted slices that are `in_migration` to the user
immediately; their manifests carry stale hashes and their characterization
tests may no longer describe reality.

## Query reference (for any agent needing repo facts)
- `stats` — repo shape
- `entrypoints [--kind http_route|job|consumer|cli|main]`
- `refs <file> [--reverse]` — who does this file import / who imports it
- `symbol <name>` — where is this defined
- `closure <entrypoint-id>` — transitive footprint
- `dead` — unreachable + zero-churn candidates
- `slice-context <slice-id> --budget <tokens>` — bounded bundle for migration agents
