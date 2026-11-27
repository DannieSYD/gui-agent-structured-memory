# OSExpert Long-Horizon baseline

For trajectory-based lesson distillation and a frozen, paired control experiment,
see [the desktop self-evolution prototype](desktop_self_evolve.md).

This baseline uses the unchanged OpenVLHarness `MainAgent` loop, image memory,
local `Zoom_In_Tool`, and the desktop capability from `examples/osworld.py`.
It uses Kimi K3 through the configured API; the desktop VM runs on CPU/KVM.
No cross-task skills or self-evolution updates are enabled.

The scope is the released **30-task Long-Horizon subset** of
[OSExpert-Eval](https://github.com/Lumos-Jiateng/OSExpert), consisting of 6 GIMP,
9 Calc, 7 Impress and 8 Writer tasks. This is a subset of the 113-task benchmark.

## Prepare and check

Keep task assets and results outside the OpenVLHarness source directory. With
OSExpert and OSWorld checked out, run:

```bash
python examples/osexpert.py \
  --osexpert-repo /path/to/OSExpert \
  --osworld-repo /path/to/OSWorld \
  --output-dir /path/to/benchmarks/osexpert-long-horizon
```

The preflight copies task definitions, adds stable runtime IDs, merges upstream
`config` and `initialization`, checks evaluator names, and prefetches inputs and
host-only reference files. Instructions, evaluator functions, expected results
and scoring options are preserved. Commits and asset checksums are recorded.
References and evaluator configuration are never supplied to the model.

With OSExpert commit `ed8673d900293967388615b95301596eb4a1cc15` and the current
OSWorld checkout, 28 tasks are runnable. Two have missing upstream graders:

- `gimp/gimp_T5`: `check_palette_only`.
- `gimp/gimp_T6`: `check_rect_overlay_position_and_size`.

These remain in historical/native-mode manifests with `blocked_preflight` and a
null score. The author later supplied the missing functions as an issue
attachment; see the explicit restoration mode below. Report scored-task coverage
alongside success rate; do not describe a partial or locally repaired result as
a complete 30-task official score.

## Run

Use the prepared OSWorld Python environment with OpenVLHarness installed.
Set `FLASHFLAME_API_KEY` in the environment or use the hidden `--prompt-key` prompt:

```bash
python examples/osworld.py \
  --osworld-repo /path/to/OSWorld \
  --vm /path/to/OSWorld/docker_vm_data/Ubuntu.qcow2 \
  --task-root /path/to/benchmarks/osexpert-long-horizon/tasks \
  --task-list /path/to/benchmarks/osexpert-long-horizon/task_list.json \
  --cache-dir /path/to/benchmarks/osexpert-long-horizon/cache \
  --preflight-report /path/to/benchmarks/osexpert-long-horizon/preflight.json \
  --benchmark OSExpert-Eval/Long-Horizon \
  --model kimi-k3 --base-url https://api-staging.flashflame.ai/v1 \
  --max-steps 50 --max-iterations 75 --max-tokens 4096 \
  --task-timeout 900 --api-retries 5 \
  --output-dir /path/to/runs/osexpert-kimi-baseline --prompt-key
```

Five retries permit six total attempts per logical API request. Transient HTTP
errors and transport failures use exponential backoff with jitter, with each
delay capped at 30 seconds. The rollout deadline is checked before each HTTP
attempt and desktop action; a backoff interval or in-flight operation can extend
the nominal deadline slightly. Initialization and grading are timed separately.
Each task gets a fresh VM state and fresh question memory. Failed requests are
not retried by rerunning the entire task.

## Inspect

`progress.json` identifies the active task and completed count. `summary.json`
is checkpointed after every task; `run_manifest.json` records the fixed settings,
source commits and code/prompt hashes. Each task includes screenshots,
`actions.jsonl`, `api_requests.jsonl`, a native `trajectory.json` and its summary.

`python examples/desktop_report.py /path/to/run` writes `aggregate.json` with
scored-task coverage and accuracy excluding infrastructure errors. Pass
`--watch-pid <runner-pid>` to update it until the background run finishes.

For hourly reports back to an existing local Codex conversation, run this on the
same host as the runner and the Codex daemon (the job file contains `pid` and
`launched_at`, never credentials):

```bash
python examples/desktop_monitor.py /path/to/run \
  --job-file /path/to/run.job.json --thread <existing-codex-thread-id>
```

The monitor uses fixed 3,600-second wall-clock slots and `codex queue` to deliver
snapshots to that conversation. It sends one final report when the run finishes
or exits unexpectedly, then stops. The host and Codex daemon must remain running
to process queued reports. Snapshots, delivery receipts and the next report time
are saved under `hourly_monitor/`. Use `--preview` to inspect a report without
sending it; create `hourly_monitor/STOP` to stop monitoring without stopping the
baseline. A file lock prevents duplicate monitors for the same run.

Timing fields distinguish model HTTP calls and retry waits, desktop execution,
setup, grading and total wall time. `completed`, `budget_exhausted`,
`inference_error`, `setup_or_evaluation_error` and `blocked_preflight` distinguish
model outcomes from infrastructure problems. A zero is an evaluator result;
a null score means no valid score was obtained.

## Re-evaluate infrastructure failures

Use an independent output directory to retry the original baseline's API,
initialization and grading failures without adding retrieved lessons:

```bash
python -m examples.desktop_recovery \
  --baseline /path/to/original-baseline \
  --prepared /path/to/prepared-osexpert \
  --osworld-repo /path/to/OSWorld --vm /path/to/Ubuntu.qcow2 \
  --output-dir /path/to/recovery-run --prompt-key
```

This preserves the baseline model, prompt and budgets: 50 desktop steps, 75
regular model iterations, 4096 output tokens per request, 900-second rollout and
five additional API retries. It applies the documented Writer T7 setup-path and
scalar-null grading compatibility repairs. Missing native graders stay blocked
unless `--repair-known-graders` is explicitly selected. Source snapshots, copied input assets,
task definitions and a baseline-summary integrity check are recorded.

Fresh inference results and regrading of already frozen artifacts should be
reported separately. API failures remain infrastructure errors even when the
subsequent native evaluator produces a raw zero. An exhausted time budget does
not imply the step cap was reached: rejected tools and zoom calls also use time,
and a desktop step may group multiple literal GUI calls.

### Recovering from project rate limits

The paced recovery mode is separate from the original runner's retry policy.
Inspect the actual 429 message: project input TPM, output TPM and RPM are
per-minute rate limits, not evidence of exhausted credits. Other callers may
share the project; the observed endpoint does not expose numeric quota limits.

In this prepared workspace, validate the paced client against an existing
baseline's long screenshot history before starting another recovery batch:

```bash
python -m examples.validate_kimi_pacing \
  --output /path/to/new-readiness-check --min-interval 20 --prompt-key
```

Add these arguments to the recovery command above, using the resulting report
within five minutes and the same credential:

```text
--runnable-only --min-request-interval 20 \
--readiness-report /path/to/new-readiness-check/readiness.json
```

All HTTP attempts share a minimum start interval and project cooldown. A 429
honors `Retry-After` (seconds or HTTP date), including waits above 30 seconds;
without a header it waits 65 seconds. Five extra retries still mean at most six
attempts. Persistent 429 stops the batch and preserves unattempted task names.
The 900-second rollout budget includes pacing and cooldown; report
`client_wait_seconds` separately. Successful cached probes cannot guarantee
capacity for changing, uncached screenshots.

This mode also waits for the exact task input-cleanup command to finish before
uploading files, avoiding an asynchronous cleanup/upload race. Task inputs,
goals, model settings and scoring rules are otherwise preserved. Keep known
native grading defects separate from reliable success/failure results.

### Task-scoped grading repairs

`examples.desktop_recovery --repair-known-graders` opts into the separately
identified `osexpert-goal-compat-v2` protocol. Earlier frozen audits used `v1`;
the existing T1/T4/Writer T3 wrappers retain their v1 repair IDs. Native historical
scores are preserved; report compatibility regrades independently from fresh inference.

- GIMP T1 recognizes a closed left toolbox in a saved multi-window session;
  closing only that toolbox does not require hiding the right docks as well.
- GIMP T4 aligns the structural reference with the required horizontal flip.
  For JPEG output, it derives the reference with the export's quantization and
  subsampling settings; the native 0.9 and 0.99 thresholds are preserved.
- Writer T3 reads the document's Western default fonts from DOCX styles,
  including inheritance and theme fonts, instead of parsing the ZIP as registry
  XML. Missing or ambiguous evidence raises a grading error.
- GIMP T3 fails a reference sanity check before inference because its released
  final gold image cannot pass the configured brightness/contrast metrics.
  No replacement official score is invented for that task.

Repairs are limited to these task IDs. Applied wrappers are recorded in grading
components and the run manifest; strict mode does not hide a metric error behind
another component's zero. This flag changes grading interpretation, not the
model, tools or inference budget, and does not guarantee task success.

### Restore the missing GIMP T5/T6 graders

The [author's issue response](https://github.com/Lumos-Jiateng/OSExpert/issues/2)
links an additional `expert_evaluators_lh_us.py` file. Its SHA-256 is pinned as
`cbcc1c4b4ae5668598bb939c1911acea260d032d93e72e0b648d94745cdeb94e`.
`examples/desktop_missing_graders.py` restores these tasks only in explicit
repair mode, without changing the OSWorld checkout or historical results:

- **T5:** match the author's palette-only criterion (`P` image mode), retaining
  the existing native text-left metric and AND conjunction. A low-color RGB
  image does not pass the palette check. The export filename is selected in full
  and set to the PNG path the getter actually reads.
- **T6:** use a separately identified local visual-outcome metric. The author's
  function reverses OSWorld's result/expected arguments, checks a left-side
  position, and chooses the second-rarest color as its rectangle. The published
  gold shows an upper-left overlay with screenshot artifacts and fails its own
  metric. The export script also types a different filename than its getter.
  Merely importing that function would not yield a reliable evaluation.

The repaired T6 checks against the frozen input images: original canvas,
unchanged background outside the overlay (at most 2 channel levels), the correct
overlay content, width and height 160 ± 3 pixels, and top/right edges within
3 pixels of the corner. It compares four common resize algorithms, requiring
mean absolute RGBA error ≤ 2 and at least 99% of pixels within 16 channel levels.
These are explicit **local** tolerances. It verifies flattened PNG appearance;
editable layers cannot be established from that artifact. Evidence, thresholds,
source hashes and per-metric repair IDs are saved with each new run.

To restrict a future recovery to these two tasks, add to the recovery command:

```text
--tasks gimp/gimp_T5 gimp/gimp_T6 --repair-known-graders --runnable-only
```

The launcher forwards these options as well. Preserve the same inference budget
and use a new output directory. Rate-limited service use still requires the
fresh representative readiness check described above. Neither task has an
existing baseline trajectory to regrade: both were blocked before inference.
Offline positive/negative controls validate graders, not model success. T5 has
now passed both metrics in a live CPU/KVM run with a verified palette PNG. T6
used Photopea (explicitly permitted by the user); the GIMP-specific exporter
produced no PNG. Its raw zero is therefore a missing scoring artifact, not a
valid model failure. Export recovery must preserve the original trajectory,
verify any replay against its final screenshot, make no task-content edits,
and report recovered local grading separately from fresh inference.
`examples.desktop_photopea_export.export_photopea_png(chromium_port)` exports
the active document through Photopea's documented browser messaging API, with
no task edits or model calls. It rejects missing/ambiguous pages and invalid
PNG responses. Use it only when the protocol explicitly allows Photopea;
export failures must be reported as scoring infrastructure errors.

### Parallel reruns with only a turn limit

`examples.desktop_parallel_recovery` is a separate protocol for explicitly
selected reruns. It starts one independent CPU/KVM desktop per task, retains
the baseline system prompt and tools, and uses no retrieved lessons. Its budget
is **75 logical model requests**, 4096 output tokens per request, and a
configurable transport retry limit (five additional retries by default). There is no task wall-clock deadline or separate
desktop-step cap. The optional extra final request is disabled; retries remain
within the same logical request. Each HTTP attempt still has a 180-second
timeout so a dead connection cannot hang indefinitely.

Pass the same baseline, prepared dataset, OSWorld repo, VM and output-directory
arguments as the recovery command, followed by `--tasks` and the requested task
IDs. This runner applies the documented grader/setup repairs, records frozen
source and input hashes, and preserves historical runs. It requires
`FLASHFLAME_API_KEY` in the environment.

Use `--workers 4 --api-retries 10` to cap simultaneous desktop tasks at four
and allow ten additional HTTP attempts per logical request (eleven attempts
including the initial request). These values are passed into the actual model
adapter and recorded in the manifest. Remaining tasks queue without consuming
their model turns. Defaults retain the earlier five-retry behavior and one
worker per selected task. `progress.json` separates active and queued tasks.

All workers share a FIFO API admission queue with at least 20 seconds between
request starts and a shared server-directed cooldown. Parallel desktop state
does not imply unrestricted API capacity. Runtime, API time, queue/cooldown time,
HTTP errors and model-turn counts must be reported separately. This budget is
different from the earlier 900-second/50-step protocol; label comparisons and
mixed-history summaries accordingly, and keep T6's local score separate.
