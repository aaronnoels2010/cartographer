---
mode: ask
description: Show partition and migration status - slices by status, drift events, open seams, ambiguity queue.
---
Read state/partition_state.json, query the slices table via the cartographer
CLI, and list .cartographer/seams/. Present a compact table: slice, name,
status, order, seams open, drifted?, plus LOC migrated vs remaining. Flag
anything in_migration that is drifted or has an unanswered blocking question
as URGENT.
