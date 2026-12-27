# Live Policy-Gated Merge Evidence

## R1 - Automatic documentation merge

[Pull request #1](https://github.com/vikramv786/shipyard-target-demo/pull/1)

Rule: MERGE-T0-AUTO

Result: Automatically merged by the Shipyard GitHub App.

## R5 - Stale approval refused

The original approval was bound to an earlier commit. After the PR
branch was updated, Shipyard refused the stale approval without
performing any GitHub writes.

![Stale approval blocked](screenshots/r5-stale-approval-blocked.png)

## R5 - Authenticated human approval and merge

[Pull request #10](https://github.com/vikramv786/shipyard-target-demo/pull/10)

Rule: MERGE-T1-DEFAULT

Result: Successfully merged after authenticated human approval
through the Streamlit dashboard.

![R5 approved and merged](screenshots/r5-approved-and-merged.png)

