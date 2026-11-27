# Desktop v7.1 and the capped Sol pilot

v7.1 is an opt-in repair to v7. Existing sources and saved runs remain intact.
It requires an explicit `node` on every operation. A desktop action's declared
`write_scope` must match that node's original requirement scopes; unknown effects
may still use `['*']`. Switching application tabs does not switch ownership.
Scopes and semantic visual checks remain model judgments, not an external oracle.

The bounded working view exposes `finish_readiness`: original requirements still
unverified, open repairs, remaining primary requests, and legal stop reasons.
Terminal controls must select `node='task'`. `DONE/complete` requires all original
obligations to pass the existing checks. Qualified endings use `FAIL` and disclose
limits. The final request offers only this terminal function; it does not add an
extra request or manufacture verification. Native grading runs after inference
and cannot set the model's verification state.

## Fixed pilot

`examples.desktop_sol_pilot` runs five development tasks: GIMP T2, Calc T8,
Impress T2, Writer T4 and Calc T4. They have native graders; no metric is replaced.
This small, previously inspected development sample is not a held-out evaluation.

Each task allows 75 primary requests, 4,096 output tokens per request, 180-second
HTTP timeouts and up to 10 additional retries. There is no task-wide time limit
or separate desktop-step cap. Tasks run serially on a CPU/KVM desktop. Model,
reasoning and tier are pinned to `gpt-6.1-sol`, `medium`, and Standard/default.
The bounded projection retains at most two complete recent tool groups, four
images, 24,000 estimated text tokens and 120,000 text bytes. There is no auxiliary
model or experience library.

The Responses bridge replays complete native output items for retained groups,
including encrypted reasoning and assistant phase. It uses `store:false` without
`previous_response_id`. Exact request bodies and responses are saved compressed;
authorization headers are never saved. Keep `OPENAI_API_KEY` in process memory.

## Spending and reporting

One locked, durable ledger caps the whole pilot at $100. Before every physical
attempt, including retries, it reserves $5.40: more than the documented entire
context plus 4,096 output tokens at the configured worst long-context rate.
Known usage releases unused reservation. Lost requests or missing usage keep the
entire reservation; missing cache-write partitions receive conservative pricing.
The pilot stops before a send that cannot be funded. Quota/auth/schema failures
stop the batch; they do not consume ten useless retries.

The report separates native success/valid coverage, infrastructure failures,
cost truncation, model verification, and known-usage cost bounds. Price estimates
are not an invoice. All attempts and unprocessed tasks remain visible.

## Offline checks

```bash
python -m pytest tests/test_desktop_task_graph_v7_1.py tests/test_desktop_sol_responses.py tests/test_desktop_openai_budget.py tests/test_desktop_sol_pilot.py -q
python -m examples.desktop_sol_pilot --help
```

Pass `--preflight-only` with the prepared task, OSWorld, VM and output paths to
validate cached assets and unchanged graders without starting a VM or calling a
model. Online execution needs host Docker/KVM access and outbound OpenAI access.

Pricing and API contract: [Sol model](https://developers.openai.com/api/docs/models/gpt-6.1-sol),
[function calls](https://developers.openai.com/api/docs/guides/function-calling),
[reasoning replay](https://developers.openai.com/api/docs/guides/reasoning),
[prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching).
