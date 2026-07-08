---
mode: agent
description: Build the full deterministic index of a repo (layers 0-3), audit entry point coverage, and report stats.
---
Follow .github/chatmodes and copilot-instructions.md. Input: ${input:repo:Path to the repo root}

1. Run `python -m cartographer.cli --db .cartographer/index.db index ${input:repo}`
2. Run `stats`; sanity-check file count, languages, LOC against expectations.
3. Perform the entrypoint-verifier checklist (.github/chatmodes/entrypoint-verifier.chatmode.md)
   inline: read dependency manifests, verify each framework's entry style is
   covered by EP_PATTERNS in cartographer/indexer.py, fix gaps, reindex,
   re-verify counts against targeted `rg -c` greps until mismatches < 2% or explained.
4. Ask whether runtime evidence (per-entrypoint hit counts) is available;
   if yes, `load-hits` it and present the `dead` report as a confirm-dead queue.

Report: files, LOC by language, edges, entrypoints by kind, dead candidates.
