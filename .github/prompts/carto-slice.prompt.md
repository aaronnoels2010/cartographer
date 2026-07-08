---
mode: agent
description: Prepare one slice for migration - just-in-time behavioral inventory, annotations, and the bounded context bundle.
---
Input: ${input:slice:Slice id, e.g. slice-003}
Preconditions: slice status approved, latest /carto-validate verdict READY.

1. Perform the module-annotator checklist for the slice (layer 5, cache by hash).
2. Perform the behavior-inventorist checklist to fill behavioral_inventory in
   the manifest; route open_questions to the human and WAIT on any question
   flagged blocking.
3. Emit the bundle: `python -m cartographer.cli --db .cartographer/index.db slice-context ${input:slice} --budget 60000`
4. Set slice status in_migration; hand manifest + bundle to the migration
   workflow. Characterization tests are captured against the OLD system
   before any new-stack code is written.
