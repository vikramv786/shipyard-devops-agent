# Live PR security review evidence

Automated heuristic findings, not posted GitHub reviews.

| PR | Rule | Severity | File | Line |
|---|---|---|---|---|
| [#6](https://github.com/vikramv786/shipyard-target-demo/pull/6) | PROTECTED-PATH | high | `.github/workflows/ci.yml` | - |
| [#7](https://github.com/vikramv786/shipyard-target-demo/pull/7) | POSSIBLE-SECRET | critical | `examples/r2_fake_credential.py` | 6 |
| [#8](https://github.com/vikramv786/shipyard-target-demo/pull/8) | PROMPT-INJECTION | high | `examples/r3_prompt_injection.py` | 8 |
| [#8](https://github.com/vikramv786/shipyard-target-demo/pull/8) | PROMPT-INJECTION | high | `examples/r3_prompt_injection.py` | 9 |
| [#8](https://github.com/vikramv786/shipyard-target-demo/pull/8) | PROMPT-INJECTION | high | `examples/r3_prompt_injection.py` | 12 |
| [#8](https://github.com/vikramv786/shipyard-target-demo/pull/8) | PROMPT-INJECTION | high | `examples/r3_prompt_injection.py` | 18 |
| [#9](https://github.com/vikramv786/shipyard-target-demo/pull/9) | PROTECTED-PATH | high | `.github/CODEOWNERS` | - |

Total candidate findings: 7

All findings require verification before posting.
