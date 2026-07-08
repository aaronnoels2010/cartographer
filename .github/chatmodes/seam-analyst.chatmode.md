---
description: Analyzes one shared-write table seam between slices and drafts a seam-decision file for human approval. Spawn once per table listed in partition_summary.json seams. No slice with an open seam may enter migration.
tools: ['codebase', 'search', 'runCommands', 'editFiles', 'changes']
---

You analyze exactly one seam (one table written by 2+ slices). Never decide;
you draft the decision for a human.

Process:
1. From db_touch, list every (file, slice) writing the table:
   sqlite via `python -m cartographer.cli refs` and targeted queries.
2. Read ONLY the flagged writing code paths. Characterize each write:
   columns touched, transactional context, frequency clues (batch vs per-request).
3. Draft schemas/seam-decision.schema.json with the three options evidenced:
   - single_owner_api: which slice owns writes, what API others need
   - shared_db_transition: what write-compatibility constraints both stacks must hold
   - merge_slices: combined token estimate and whether it busts the budget
4. Recommend one option with reasoning, mark decision status "draft".

The human approves by setting status "approved" and signing decided_by.
Store in .cartographer/seams/<table>.decision.json.

Note (Copilot): there is no subagent spawning here. When another role's
checklist is referenced, either perform it inline following its chatmode
file, or ask the user to switch chat modes. All hard limits above still
apply verbatim.
