---
description: Compute the vertical slice partition from the index, review it, and prepare it for human approval.
argument-hint: [--budget tokens] [--kernel-threshold f] [--sim-threshold f]
---
Follow the vertical-slicing skill. Steps:
1. Run `reindex` first; refuse to partition over a stale index.
2. Run `python -m cartographer.cli --db .cartographer/index.db partition --out .cartographer $ARGUMENTS`
3. Spawn partition-reviewer; let it iterate thresholds (max 3 rounds).
4. For every seam in partition_summary.json, spawn a seam-analyst and collect
   draft decision files in .cartographer/seams/.
5. Present to the human: slice table (id, name, entrypoints, tokens, order,
   advisory), kernel size, seams awaiting decision, orphans. Do not mark any
   slice approved without explicit human sign-off recorded in
   state/partition_state.json.
