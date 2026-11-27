# Graph-authority B: audit artifacts

This directory contains post-inference analysis only. Nothing here is exposed to
the evaluated model as an inference tool or task-specific lesson.

- `report.html`: self-contained comparison and actual-input graph explorer.
- `report.json` / `report.md`: machine-readable and text findings, including failures.
- `configuration_diff.json`, `system_prompt.diff`, `tools.diff`, `core_agent.py.diff`:
  changes from old B. The original core did not have a separate A/B snapshot;
  the unchanged Git HEAD baseline and new frozen core are included explicitly.
- `offline_tests.txt` / `validation.json`: offline regression results and source hashes.
- `old_B_discovery_excerpt.json`: diagnostic old failure, never supplied to new B.
- `ab_integrity_before.json`, `v4_integrity_before.json`: preserved old raw inventories.
- `new_raw_integrity_after.json`: inventory frozen after the new run ends.
- `post_inference_artifact_review.json`: unchanged native effective-style extraction;
  conditional formatting and blank-region differences remain included.
- `progress_reports.jsonl`: one read-only watcher's half-hour and completion reports.
- `qa.json`, `qa-report.png`: offline browser verification; GPU disabled.

New raw run is the sibling directory `osexpert-calc-t8-graph-authority-b-v1/`.
Its case directory is `memory/libreoffice_calc/libreoffice_calc_T8/`:

- `trajectory.json`, `actions.jsonl`, captured PNGs: model/tool trajectory.
- `memory/snapshot_*.json` and `.mmd`: complete graph evolution.
- `memory/graph_transitions.jsonl`: plans, findings, reviews, repairs and rejections.
- `context_audit/working-view-request-*.json`: views checked against actual wire data.
- `context_audit/source_history/`: lossless original message archive, including images.
- `payload_audit/http_payloads.jsonl` and manifests: reconstructable prepared HTTP
  bodies with hashes; authorization headers are not archived.
- `api_requests.jsonl`: all attempts, errors and available provider usage.
- `artifact_diagnostics.json`, `result.txt`: original post-inference native results.

The raw run also contains its source snapshot, task, manifest, cache and summary.
Credentials stay outside files. Missing usage is unknown. Planning, maintenance and
recall use the same primary-model budget; there is no auxiliary model.

Old raw directories remain separately available as
`osexpert-calc-t8-context-ab-v1/` and
`osexpert-calc-t8-structured-memory-v4-sufficiency-v1/`.
One repeated development case cannot establish general performance improvement.
