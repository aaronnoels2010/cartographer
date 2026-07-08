---
mode: agent
description: Compute the vertical slice partition from the index, review it, and prepare it for human approval.
---
1. Run `python -m cartographer.cli --db .cartographer/index.db reindex <repo>` first;
   refuse to partition over a stale index.
2. Run `python -m cartographer.cli --db .cartographer/index.db partition --out .cartographer`
   (optional: --budget, --kernel-threshold, --sim-threshold).
3. Perform the partition-reviewer checklist (.github/chatmodes/partition-reviewer.chatmode.md)
   inline; iterate thresholds at most 3 rounds, then escalate remaining
   judgment calls to the user with both options laid out.
4. For every seam in partition_summary.json, perform the seam-analyst
   checklist per table and write draft decision files to .cartographer/seams/.
5. Present: slice table (id, name, entrypoints, tokens, order, advisory),
   kernel size, seams awaiting decision, orphans. Do not mark any slice
   approved without explicit human sign-off recorded in state/partition_state.json.
