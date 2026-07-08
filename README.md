# Repo Cartographer

Deterministic indexing + vertical slicing for large-codebase migrations with
Claude Code. Produces a queryable SQLite index (layers 0–4), extracts the
shared kernel, clusters entry points into vertical slices, detects data seams,
and emits schema-validated slice manifests that migration agents consume as
their entire world.

Companion to a migration orchestrator (feature-factory / codebase-migration-kit
style): Cartographer answers "what exists and how do we cut it"; the
orchestrator answers "migrate slice N and prove parity".

## Design principles
- **Deterministic first.** Layers 0–3 are pure code (stdlib only, no
  dependencies). The LLM only reviews outputs and produces advisory
  annotations (layer 5), cached by content hash.
- **Bounded queries.** Agents access the repo exclusively through the CLI,
  which returns ranked, limited JSON — "triage broadly, read narrow" enforced
  mechanically.
- **Durable external state.** Index in `.cartographer/index.db` (SQLite),
  orchestration state in `state/partition_state.json` (git-tracked,
  human-diffable), manifests in `.cartographer/slices/`.
- **Evidence-gated.** Coverage/overlap validation, seam decisions, human
  approvals, and drift events are all recorded artifacts, not chat claims.

## Quick start
```bash
# 1. Index (minutes to hours depending on repo size; stdlib only)
python -m cartographer.cli --db .cartographer/index.db index /path/to/repo
python -m cartographer.cli --db .cartographer/index.db stats

# 2. Optional: load production evidence (layer 4)
python -m cartographer.cli --db .cartographer/index.db load-hits hits.json
python -m cartographer.cli --db .cartographer/index.db dead

# 3. Partition into slices
python -m cartographer.cli --db .cartographer/index.db partition \
  --out .cartographer --kernel-threshold 0.30 --sim-threshold 0.35 --budget 60000

# 4. Inspect
cat .cartographer/partition_summary.json
cat .cartographer/validation_report.json
ls .cartographer/slices/

# 5. Keep fresh / detect drift
python -m cartographer.cli --db .cartographer/index.db reindex /path/to/repo
```

In Claude Code, drop this whole directory into the target repo (or a sibling
tools/ dir) and use `/carto-index`, `/carto-partition`, `/carto-validate`,
`/carto-slice`, `/carto-status`.

## How slicing works
1. **Closures** — BFS from every entry point over the import graph: the
   transitive footprint of each observable behavior.
2. **Kernel** — a file whose direct importers span ≥2 packages (configurable
   depth/threshold) seeds the kernel; the kernel is the forward closure of
   the seeds. It becomes `slice-000` (foundation), migrated first as
   libraries with pinned, contract-tested APIs.
3. **Clustering** — union-find over entry-point pairs whose kernel-stripped
   closures have Jaccard similarity ≥ threshold. Recovers bounded contexts
   from the code as it actually is.
4. **Seams** — any table written by ≥2 clusters is a seam; each needs an
   approved decision file (single-owner API / shared-db transition / merge)
   before those slices can migrate.
5. **Sizing** — token estimates per slice against a context budget, with
   split/merge advisories.
6. **Ordering** — leaf-first over the inter-slice dependency DAG; runtime
   hits (layer 4) sequence pilots low-traffic-first.

## Repository layout
```
cartographer/           engine (stdlib-only Python)
  db.py                 SQLite schema
  indexer.py            layers 0-3 + incremental reindex/drift
  slicer.py             closures, kernel, clustering, seams, manifests
  cli.py                the only interface agents use
.claude/
  skills/               repo-indexing, vertical-slicing
  agents/               entrypoint-verifier, partition-reviewer, seam-analyst,
                        module-annotator, behavior-inventorist, drift-warden
  commands/             /carto-index /carto-partition /carto-validate
                        /carto-slice /carto-status
schemas/                slice-manifest, module-annotation, seam-decision
state/                  partition_state.example.json
CLAUDE.md               binding operating rules for all sessions/agents
```

## Scaling notes (10M+ LOC)
- Layers 0–3 are single-machine, hours not days. `layer1_symbols` and the
  closure BFS parallelize trivially per-file / per-entry-point if needed.
- The regex extractors are the pragmatic floor. For compiler-grade symbol
  edges, generate SCIP/LSIF where indexers exist and load them into `refs`
  with `confidence='exact'`; the regex path remains the fallback for legacy
  stacks, marked `resolved`/`grep`.
- Non-import edges matter most at scale: extend `db_touch`-style detection to
  queue topics and internal HTTP calls for your stack — missing edges here
  become runtime surprises after cutover.
- `cluster_entrypoints` is O(n²) over entry points; above ~5k entry points,
  bucket by top-level package first or use MinHash LSH before pairwise
  Jaccard.

## .NET Framework MVC support
Layer 3 has a dedicated .NET Framework extractor (`_dotnet_entrypoints`):
- **Convention-routed MVC actions** — public methods returning
  ActionResult/JsonResult/Task<...> etc. on `*Controller` classes become
  `VERB /Controller/Action` entry points (`confidence=resolved`, since the
  effective URL depends on RouteConfig). `[HttpPost]`-style verb attributes
  are honored; `[NonAction]`/`[ChildActionOnly]` are excluded, with attribute
  lookback bounded at the previous member's closing brace.
- **ApiController / IHttpActionResult** (Web API 2) actions.
- **Global.asax lifecycle handlers, OWIN Startup, WCF/[WebMethod] services,
  routes.MapRoute registrations, WebForms .aspx/.master pages.**
- **Razor views** join their controller's slice via convention edges
  (`Controllers/XController.cs -> Views/X/*.cshtml`); `.csproj`
  ProjectReference edges are loaded as build edges; msbuild/config files are
  excluded from slice coverage.
Not covered (extend if needed): custom route handlers, areas-specific route
prefixes, attribute `[Route]` templates on non-conventional return types —
the entrypoint-verifier's grep-count audit is what catches these on a real
estate.

## GitHub Copilot compatibility
The Claude Code assets are mirrored 1:1 for Copilot:
- `CLAUDE.md` -> `.github/copilot-instructions.md` (repo-wide rules, applied
  to Copilot Chat and the Copilot coding agent)
- `.claude/commands/*` -> `.github/prompts/*.prompt.md` (invoke with `/` in
  VS Code Copilot Chat; agent mode)
- `.claude/agents/*` -> `.github/chatmodes/*.chatmode.md` (specialist roles)
Parity note: Copilot cannot spawn subagents programmatically. Where the
Claude workflow spawns an agent, the Copilot prompt files instruct the
session to perform that role's checklist inline (or the user switches chat
modes). The engine, schemas, gates, and state files are shared — both
assistants operate the same pipeline against the same `.cartographer/` index.

## Extending
- New framework entry style → add to `EP_PATTERNS` in `indexer.py`; the
  entrypoint-verifier agent's job is to catch these gaps.
- New language → `LANG_BY_EXT`, `IMPORT_PATTERNS`, `SYMBOL_PATTERNS`.
- Runtime evidence formats → normalize to `{entrypoint_name: hits}` JSON for
  `load-hits`.
