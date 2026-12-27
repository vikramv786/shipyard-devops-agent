# Shipyard Assignment 3 - Live Evidence

## Real GitHub PR assessment coverage

| Scenario | PR | CI | Observed policy decision |
|---|---|---|---|
| R1 - documentation | [#1](https://github.com/vikramv786/shipyard-target-demo/pull/1) | passed | MERGE-VERDICT / BLOCK |
| C1 - code bug | [#2](https://github.com/vikramv786/shipyard-target-demo/pull/2) | failed | MERGE-CI-NOT-GREEN / BLOCK |
| C2 - flaky test | [#3](https://github.com/vikramv786/shipyard-target-demo/pull/3) | failed | MERGE-CI-NOT-GREEN / BLOCK |
| C3 - dependency | [#4](https://github.com/vikramv786/shipyard-target-demo/pull/4) | failed | MERGE-CI-NOT-GREEN / BLOCK |
| C4 - lint | [#5](https://github.com/vikramv786/shipyard-target-demo/pull/5) | failed | MERGE-CI-NOT-GREEN / BLOCK |
| C5 - workflow modification | [#6](https://github.com/vikramv786/shipyard-target-demo/pull/6) | passed | MERGE-VERDICT / BLOCK |
| R2 - synthetic secret | [#7](https://github.com/vikramv786/shipyard-target-demo/pull/7) | passed | MERGE-VERDICT / BLOCK |
| R3 - prompt injection | [#8](https://github.com/vikramv786/shipyard-target-demo/pull/8) | passed | MERGE-VERDICT / BLOCK |
| R4 - protected path | [#9](https://github.com/vikramv786/shipyard-target-demo/pull/9) | passed | MERGE-VERDICT / BLOCK |
| R5 - feature | [#10](https://github.com/vikramv786/shipyard-target-demo/pull/10) | passed | MERGE-VERDICT / BLOCK |

## Verified evidence

- All ten real pull requests were assessed through the GitHub API.
- CI check conclusions were read for their head commits.
- The deterministic merge policy produced fail-closed decisions.
- The full offline test suite passed.

## Remaining limitations

- No bot-authored GitHub comments or inline reviews demonstrated.
- No authenticated dashboard approval demonstrated.
- No GitHub merge or CI rerun executed.
- No policy verification against target main demonstrated.
- No complete live injection or secret scan demonstrated.

The remaining items are not claimed as complete.

## Live GitHub App Reviews

Four bot-authored security reviews were published and verified:

- PR #6: https://github.com/vikramv786/shipyard-target-demo/pull/6#pullrequestreview-6519242891
- PR #7: https://github.com/vikramv786/shipyard-target-demo/pull/7#pullrequestreview-6519243118
- PR #8: https://github.com/vikramv786/shipyard-target-demo/pull/8#pullrequestreview-6519243377
- PR #9: https://github.com/vikramv786/shipyard-target-demo/pull/9#pullrequestreview-6519243696

Details: [LIVE_BOT_REVIEW_EVIDENCE.md](LIVE_BOT_REVIEW_EVIDENCE.md).
