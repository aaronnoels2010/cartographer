---
description: Build the full deterministic index of a repo (layers 0-3), audit entry point coverage, and report stats.
argument-hint: <repo-root>
---
Follow the repo-indexing skill. Steps:
1. Run `python -m cartographer.cli --db .cartographer/index.db index $ARGUMENTS`
2. Run `stats` and sanity-check against the user's expectations.
3. Spawn the entrypoint-verifier agent to audit framework coverage; apply its
   EP_PATTERNS fixes and reindex until coverage mismatches are explained.
4. Ask the user whether runtime evidence (layer 4 hit counts) is available;
   if yes, load it with `load-hits` and present the `dead` report as a
   confirm-dead queue.
Report: files, LOC by language, edges, entrypoints by kind, dead candidates.
