---
mode: agent
description: Validate the current partition - coverage, overlap, seam status, drift - and report gate readiness per slice.
---
1. Run `python -m cartographer.cli --db .cartographer/index.db validate --out .cartographer`
2. Perform the drift-warden checklist (.github/chatmodes/drift-warden.chatmode.md):
   reindex, interpret drifted_slices, reset statuses, log drift events.
3. Per slice report: coverage ok / seams resolved / not drifted / sized ok,
   and an overall READY | BLOCKED(reason) verdict. READY requires all four
   plus a human approval recorded in state/partition_state.json.
