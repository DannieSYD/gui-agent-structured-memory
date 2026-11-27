# Authoritative task graph experiment

`examples.desktop_graph_eval` runs one fresh bounded-context B in a new directory.
Old A/B and v4 results stay immutable and are checked against file receipts before
and after execution. The native grader, input assets, underlying desktop/zoom/recall
capabilities and 75 primary model requests remain unchanged. Output is limited to
4096 tokens per request. There is no task wall deadline; transport keeps ten
additional retries, 180-second HTTP timeout and conservative project backoff.

The recursive `nodes` structure is the sole execution authority. Each public tool
requires an additional `graph` argument: active goal, review of an actually supplied
result, next plan, requirement links and declared effects. The first `decompose`
declares original root requirements; its plan uses empty requirement/effect lists.
Outcome children and repair children refine these immutable original requirements.
Independent outcomes need owners; edits require a ready leaf and verified dependencies.
Successful execution never directly verifies a goal.

Public assistant observations attach verbatim to their active nodes. A semantic
contradiction must create or update a required repair child and invalidate affected
ancestors and dependents. Observations remain in the compiled input until verified,
even after their original conversation groups leave the recent window. Recall must
answer missing information in the active plan; returned evidence attaches to that
same node. There is no separate issue database or auxiliary model.

Repair closure needs a post-discovery desktop invocation, fresh evidence and the
existing fixed-scope M/P checks. An invocation alone does not establish that a
document changed. M remains the model's visual judgment; P only checks its bounded
pixel proposition. The runtime cannot independently interpret prose, diagnose an
arbitrary semantic failure, or prove that every original goal was faithfully
declared. Parent completion still requires its original full scope. Replanning
restores memory facts only; no environment checkpoint or reliable restore exists.

The working view derives from active branches, ancestors, dependencies, open repairs
and unsettled observations. Text limits remain 24,000 estimated tokens / 120,000
bytes, four images and two recent complete groups. Lossless histories, graph events,
views and actual prepared HTTP-body receipts remain auditable. Oversized required
context fails explicitly rather than truncating constraints.

Finish uses `finish_review`, then `Desktop_Action DONE`. Unresolved goals remain
qualified. Optional runtime hooks preserve premature answers and consume the normal
turn budget. Schema, prompt, planning and ending change together: this is not a pure
compression ablation. One repeated development case cannot establish general benefit.
