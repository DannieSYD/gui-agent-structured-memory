# Structured GUI, graph reconciliation and evidence recovery

This directory is post-inference analysis, never a model-facing tool or lesson.
Previous A/B, B-graph and their analyses are protected by exact file inventories.

The staged implementation records are `stage1/`, `stage2/`, `stage3/`, followed
by the explicitly documented `stage3-receipt-fix/`. Each has source and diffs.
`validation.json`, `offline_tests_final.txt` record 172 passing tests and 60
subtests after the final generic receipt correction. These stage suites overlap;
their counts must not be added as independent tests.

There are two retained attempts:

- `../osexpert-calc-t8-graph-usability-b-v1/`: interrupted for a real post-commit
  receipt contradiction after 13 valid responses, before another HTTP request
  was sent. No desktop operation succeeded and no native/model score is assigned.
  `interruption.json` and `reconstructed_interrupted_trajectory.json` describe
  the interruption and losslessly reconstructed source conversation. Original
  source histories, graph snapshots, actual payloads, API usage and logs remain.
- `../osexpert-calc-t8-graph-usability-b-v2/`: the independent receipt-corrected
  formal evaluation. No tool policy, model budget or task-specific strategy was
  tuned after it started. All failures are retained.

`interrupted_usage.json` includes the first attempt's 180,330 known tokens.
`report.json` and `report.html` show the formal result and the combined usage of
both attempts, rather than hiding implementation debugging cost. Unknown usage
is not zero, and cached tokens remain in total input quantities.

The formal case directory is `memory/libreoffice_calc/libreoffice_calc_T8/`:

- `trajectory.json`, `actions.jsonl`, PNGs: model/tool conversation and desktop.
- `memory/snapshot_*.json`, `.mmd`, `graph_transitions.jsonl`: complete state history.
- `memory/tool_preflights.jsonl`, `tool_results_v6.jsonl`: rejected inputs and
  explicit graph/operation commit semantics.
- `memory/verification_outcomes.jsonl`, `claim_verifications.jsonl`,
  `tracking_methods.jsonl`: actual evidence decisions and immutable-scope methods.
- `context_audit/working-view-request-*.json`, `source_history/`: bounded input
  projections and their lossless full source archive.
- `payload_audit/http_payloads.jsonl` and manifests: reconstructable prepared HTTP
  bodies, checked against their wire hashes. Authorization headers are omitted.
- `api_requests.jsonl`: every attempt, known usage and backend failure.
- `artifact_diagnostics.json`, `result.txt`, cache: unmodified post-inference
  native evaluation and final artifacts.

Artifact/native pass, model M/P validation and correct terminal workflow are
separate results. A successful verification operation may return unpassed claims.
Partial child scope never implies full parent coverage; global preservation
remains specifically unverified without a suitable resource observer. No semantic
oracle, auxiliary model or environment-restore system is added. One repeated
development case cannot establish general efficiency or self-evolve benefit.
