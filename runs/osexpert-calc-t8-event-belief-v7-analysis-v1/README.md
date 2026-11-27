# Calc T8 v7 evaluation

One fresh evaluation of the existing event-sourced v7 protocol on the same
OSExpert Calc T8 task, model/project, native evaluator and inference budgets as v6.
The added runner selects v7 and closes its journal; it does not change v7 policy.
There is no auxiliary model, hidden task-specific repair, or local GPU job.

`validated_sources/`, `validation.json` and `offline_tests.txt` preserve the
33-test offline result and the exact selected implementation. Previous raw runs
and analyses are protected by nine exact file inventories.

Raw run: `../osexpert-calc-t8-event-belief-v7-v1/`.
The authoritative memory is `memory/libreoffice_calc/libreoffice_calc_T8/memory/events.jsonl`.
Its `graph.json` checkpoint is disposable; `derived/` is compatibility diagnostics.
`memory/context_audit/` contains actual bounded working views and full source
history, while the case-level `payload_audit/` preserves reconstructable prepared
HTTP bodies without authorization headers. `api_requests.jsonl` includes every
attempt, including failed attempts and unknown usage. Cached input is not
subtracted from total input.

`watch.py` is a read-only half-hour watcher. `analyze.py`, `metrics.py`,
`graph_audit.py` and `proof_audit.py` run after inference only; none of their
artifact or native-grade findings are returned to the model. Native artifact
score, bounded model M/P assurance, and correct workflow termination remain
separate outcomes. Raw prose is not automatically promoted to a graph finding.
A single repeated development task does not measure generalization.
