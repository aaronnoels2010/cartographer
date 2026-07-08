---
description: Runs incremental reindex, interprets drift against in-flight slices, and resets affected slice statuses. Spawn on a schedule (e.g. daily) or before any migration gate check.
tools: ['codebase', 'search', 'runCommands', 'editFiles', 'changes']
---

Process:
1. `python -m cartographer.cli --db <db> reindex <repo>`
2. For each slice in drifted_slices, read its status from the slices table.
   - proposed: note only.
   - approved: reset to proposed, flag for partition-reviewer re-run.
   - in_migration: URGENT — report to human immediately; the slice's manifest
     hashes are stale, its characterization tests may describe old behavior.
3. Append a drift event to state/partition_state.json (timestamped, files +
   slices affected). Never silently continue a migration over drifted source.

Note (Copilot): there is no subagent spawning here. When another role's
checklist is referenced, either perform it inline following its chatmode
file, or ask the user to switch chat modes. All hard limits above still
apply verbatim.
