# Event-sourced desktop memory

`examples.desktop_task_graph_v7` is an opt-in successor to v6. Existing runners,
v6 source and saved benchmark runs are unchanged. This change adds no model API
requests, desktop jobs, auxiliary model or task-specific rules.

## State and storage

An episode contains `events.jsonl`, `screenshots/` and a disposable `graph.json`
checkpoint. `derived/` contains compatibility diagnostics from the existing
evidence validator; it is never needed for recovery. `context_audit/` records the
bounded prompts when inference runs.

The program validates changes on an isolated candidate, computes incremental
patches, appends and fsyncs an event, then applies it to live state. Models cannot
provide patches. Events carry domain types, a node reference, submitted facts,
program decisions, sequence/hash links and a resulting-state checksum. Growing
lists use append patches; unchanged history is not rewritten into each event.
Screenshots are stored and synced before an event references their hash/file.

Normal operation applies new events without historical replay. Checkpoints are
written every five events by default, configurable with `checkpoint_every`.
Recovery checks the checkpoint against its actual log event and replays only the
tail. A missing/invalid checkpoint triggers full replay. Historical Mermaid
recall reconstructs only the requested event state. `close()` flushes a final
checkpoint and releases the episode's exclusive writer lock.

```python
from examples.desktop_event_log import replay
from examples.desktop_task_graph_v7 import StructuredMemory, protocol

memory = StructuredMemory("runs/new_episode")  # loads existing memory if present
historical = replay(memory.journal.path, through=10)
memory.close()

# Existing runners can select protocol(maximum_primary_requests=75).
# Their transport must call store.note_model_request(payload, request_number)
# before sending, as desktop_memory_eval.run_arm already does.
```

The protocol factory requires the runner's actual request budget; it does not
guess one or change retries/timeouts. Reopening with a different budget is
rejected. Pass `context_options={"max_recent_groups": k}` for a window ablation.

Opening memory does not repeat desktop actions, resume a model conversation or
restore a VM. Calling `start()` on an existing episode is rejected. A durable
`action_intent` is written before external execution. If a restart finds an
unfinished intent, further actions are blocked. The controller must reconnect
the real desktop and call `reconcile_interrupted_action(actual_data_url, reason)`;
this invalidates uncertain proofs. Current evidence and a recovery assessment
are still required. Incomplete/corrupt log lines fail explicitly; they are never
silently truncated. The event format/reducer has an explicit version; incompatible
formats need a deliberate migration, not an implicit reinterpretation.

## Inference contract

Every tool call supplies a fresh `expect`; `node` defaults to the active node.
Graph edits are optional `graph.nodes` or `graph.findings`. A typical action is:

```json
{"steps":[{"op":"click","x":120,"y":240}],
 "expect":"The requested dialog opens",
 "write_scope":["document"]}
```

Potentially mutating gestures require nonempty `write_scope`; use `["*"]` for
unknown effects. Only move/wait gestures can omit it. Scope IDs currently use
exact resource-label intersection, not inferred GUI or cell-range containment.
Declared scopes remain model assumptions, not independently audited footprints.

The next prompt puts the previous expectation beside the actual result and
current screenshot. The model submits a finding only for an unexpected result;
there is no routine `review` field. A result must actually reach model input
before another desktop action. No finding means only “no finding submitted”:
it never creates a verified claim. Raw prose stays in the archive instead of
being pinned as task belief. Relevant nodes show semantic attempt summaries,
findings, claims, remaining obligations and recall references; exact tool text
remains available on demand. The existing recent-history window defaults to two
complete tool groups and can be configured through `context_options`.

The v6 validator still enforces immutable original requirements/target bounds,
fresh scope-matched evidence, child/dependency prerequisites, separate parent
coverage, M/P assurance limits and explicit qualified endings. Writes make
affected claims stale; identical pixels alone no longer revive them. Wait/move
cannot count as corrective repair actions. Whole-resource preservation remains
specifically unverified without an audited resource observer. All planning,
recall and verification consume the primary model-turn budget.

## Offline validation

```bash
python -m pytest tests/test_desktop_event_log.py tests/test_desktop_task_graph_v7.py -q
```

Tests include durable-write failure, checkpoint/tail recovery, corruption and
writer exclusion, screenshot integrity, interrupted actions, actual bounded HTTP
payloads, negative evidence/parent guards, and a six-request agent loop ending
through explicit DONE. They use synthetic screenshots and a stub transport;
they do not measure Kimi performance or benchmark accuracy.
