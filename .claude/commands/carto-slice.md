---
description: Prepare one slice for migration - just-in-time behavioral inventory, annotations, and the bounded context bundle.
argument-hint: <slice-id>
---
Preconditions: slice status approved, /carto-validate verdict READY.
1. Spawn module-annotator for the slice (layer 5, cached by hash).
2. Spawn behavior-inventorist to fill behavioral_inventory in the manifest;
   route its open_questions to the human ambiguity queue and WAIT for answers
   on any question flagged blocking.
3. Emit the migration bundle: `python -m cartographer.cli --db .cartographer/index.db slice-context $ARGUMENTS --budget 60000`
4. Set slice status in_migration and hand off manifest + bundle to the
   migration orchestrator. Remind: characterization tests are captured
   against the OLD system before any new-stack code is written.
