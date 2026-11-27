# OSExpert Sol pilot result

Completed on 2026-11-08 with opt-in v7.1 and GPT-6.1 Sol. All five tasks were
processed; full-score success is 2/5 (40%). Mean native score is 0.599936.
Total wall clock was 29.9 minutes. API cost derived from complete returned usage
and official Standard rates is $6.4786765, below the $100 hard cap. This is a
usage-derived price, not an account invoice. All 282 physical requests returned
HTTP 200; no retries, infrastructure errors or missing graders occurred.

| Task | Native score | Primary requests | Wall minutes | API cost |
| --- | ---: | ---: | ---: | ---: |
| gimp/gimp_T2 | 1 | 24 | 2.42 | $0.433070 |
| libreoffice_calc/libreoffice_calc_T8 | 0 | 72 | 9.28 | $2.250456 |
| libreoffice_impress/libreoffice_impress_T2 | 1 | 63 | 6.20 | $1.149434 |
| libreoffice_writer/libreoffice_writer_T4 | 0.999679487 | 51 | 4.61 | $0.859853 |
| libreoffice_calc/libreoffice_calc_T4 | 0 | 72 | 7.12 | $1.785863 |

## How to interpret the scores

- GIMP T2 and Impress T2 received native score 1.
- Writer T4 received 0.999679487: its table metric is 1; its tab-stop metric is
  0.999358974 because of small position differences. Fractional credit is retained
  and reported separately from full-score success.
- Both Calc tasks explicitly ended with FAIL/budget_limit on request 72 of 75,
  acknowledging unverified obligations. Native OSWorld scores FAIL as zero before
  fetching output files or running artifact metrics. Their zero scores establish
  end-to-end failure, not which individual file properties were wrong. Those
  output workbooks were not retained by native grading before VM cleanup.
- This is a fixed, previously inspected development sample, not held-out evidence
  of generalization. The score covers the whole v7.1 agent and exit policy.

## Changes and validation

v7.1 requires explicit operation ownership and declared scopes, exposes exit
readiness, and guards root-level verified versus qualified endings. The observed
rollouts switched across task and repair nodes and all terminated explicitly.
The final-request-only terminal schema is covered offline; no live task needed
request 75. Visual M assurance remains model judgment, not native verification.

There is no experience library or auxiliary model. Each task allows 75 primary
requests, 4,096 output tokens, medium reasoning, Standard tier, 180-second HTTP
timeouts and ten additional retries. There is no per-task wall deadline or
separate desktop-step cap. Desktop tasks ran serially with CPU/KVM, using no local
GPU. The single durable ledger reserves before every physical attempt.

The native Python environment passed 51 offline tests and the specified Ruff
checks. Final browser checks passed for all task selectors, first/last screenshots
and mobile layout. All request body hashes, model/tier identities, complete usage,
cost arithmetic and original source snapshots were verified. Eleven prior
experiment roots remained unchanged. No credential-like data was found in new
artifacts. Keys were supplied through hidden input and child environment only.

## Artifacts

- `report.html`: standalone report with embedded screenshots, model turns, costs,
  original native scores, explicit exits and verification details.
- `report.json`, `status.json`, `timing.json`: machine-readable summaries.
- `final_validation.json`, `qa.json`: final audit and browser checks.
- `runtime_environment.json`: dependency versions and native source hashes.
- `new_raw_integrity_after.json`: completed raw file inventory and checksums.
- Raw run: `../osexpert-sol-v7_1-pilot-v1/`; source snapshots, every physical
  request/response, original task definitions, graph journals and grade records.

`launch.py` is retained for audit and refuses to overwrite this completed run.
No automatic future launcher, API polling process or benchmark monitor remains.

Pricing: https://developers.openai.com/api/docs/models/gpt-6.1-sol
