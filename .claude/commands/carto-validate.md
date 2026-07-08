---
description: Validate the current partition - coverage, overlap, seam status, drift - and report gate readiness per slice.
---
1. Run `python -m cartographer.cli --db .cartographer/index.db validate --out .cartographer`
2. Spawn drift-warden (reindex + drift interpretation).
3. For each slice report: coverage ok / seams resolved / not drifted / sized ok,
   and an overall READY | BLOCKED(reason) verdict. A slice is READY for
   migration only if all four pass and a human approval exists in
   state/partition_state.json.
