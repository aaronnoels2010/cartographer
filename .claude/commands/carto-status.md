---
description: Show partition and migration status - slices by status, drift events, open seams, ambiguity queue.
---
Read state/partition_state.json, the slices table, and .cartographer/seams/.
Present a compact table: slice, name, status, order, seams open, drifted?,
and totals (LOC migrated vs remaining based on slice status). Flag anything
in_migration that is drifted or has an unanswered blocking question as URGENT.
