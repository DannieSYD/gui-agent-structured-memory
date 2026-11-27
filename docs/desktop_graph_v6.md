# Structured tools and graph consistency experiment

`examples.desktop_graph_v6_eval` creates one independent B run. All previous
A/B, B-graph, v4 and analysis directories are hash-checked before and after it.
No original grader, reference, task asset or old result is modified.

The implementation is validated and snapshotted in three stages:

1. `desktop_actions.py` exposes explicit GUI gestures instead of Python source.
   One declared tool may contain at most 128 explicit gestures, validated before
   any execution. Literal values compile to the same restricted PyAutoGUI bridge.
   Unknown keys, non-ASCII typewrite input and invalid coordinates fail by field;
   there is no clamping or ambiguous correction. `parallel_tool_calls=false` is
   requested, and the agent entry rejects an entire multi-function response.
   Rejected batches are never converted to sequential calls.
2. `desktop_task_graph_v6.py` keeps nodes authoritative and derives remaining
   obligations and the ready frontier. A child assessment changes aggregation;
   it does not discard unchanged independent parent proofs. Partial assessments
   retain previously supported own requirements. A child proof does not fill a
   missing broader parent proof. Semantic contradictions and actual relevant
   changes still withdraw affected conclusions.
3. `desktop_evidence_recovery.py` maps failed bounded checks to specific evidence
   needs. Repeating material inputs with changed wording is blocked. Fresh
   captures, complete original-scope crops or a genuinely new tracking method
   can permit another check. Alternate anchors come only from the ORIGINAL bound
   image and are appended; original region, baseline, scope, scale and proposition
   stay fixed. Global preservation remains a named capability limitation without
   an audited resource observer. Other supported claims remain supported.

Field validation precedes graph commit. The graph update itself is transactional;
rejected updates restore goal facts and never claim an environment rollback.
A successful graph commit precedes the tool operation. Later refusals explicitly
report `graph_committed=true`, `operation_applied=false`; an execution exception
can mean partial/uncertain desktop execution. Tool operation success and claim
verification are separate fields. Read-only memory receipts do not require a
separate semantic goal-review turn; desktop/image outcomes still do.

An explicit terminal Desktop_Action includes `finish_review` and DONE/FAIL in
one declared operation. The receipt names unverified requirements before terminal
control. `complete` requires the bounded checks and reviews; qualified endings
retain specific evidence/capability/budget limitations. No automatic DONE is
injected, no extra final model request is added, and ending never implies all
claims passed. Memory replanning does not restore the desktop.

The new prompt and tool schemas are recorded configuration differences. Model,
remote project, 75 logical model requests, 4096 output tokens, 180-second HTTP
timeout, ten additional retries, pacing and native desktop/evaluator match the
preceding B as closely as possible. No task wall deadline, auxiliary model,
document reader or semantic oracle is added. Actual prepared HTTP bodies,
lossless source histories, bounded views, graph evolution, errors, evidence
decisions and final artifacts are preserved for post-inference audit.
