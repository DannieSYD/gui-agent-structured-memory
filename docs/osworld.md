# OSWorld with OpenVLHarness

`examples/osworld.py` connects the native `MainAgent` loop and multimodal memory
to an external [OSWorld-Verified checkout](https://github.com/xlang-ai/OSWorld).
It adds `Desktop_Action` for guest-side PyAutoGUI execution and runs the existing
`Zoom_In_Tool` backend locally on CPU. Perception/search services and the tool
HTTP router are unnecessary for this configuration. This is a desktop adapter,
not the nine-capability configuration used for the paper's VQA benchmarks.

## Environment

Prepare OSWorld's Python dependencies, Docker runtime and Ubuntu QCOW2 image
according to its README. Install this repository into that Python environment:

```bash
python -m pip install -e /path/to/OpenVLHarness
```

Set `FLASHFLAME_API_KEY` securely in the shell, or pass `--prompt-key` for a hidden
interactive prompt. The runner never writes the key into configurations or logs.
No local GPU is needed; model inference uses the configured API endpoint.

## Small pilot

From the OpenVLHarness checkout, using the prepared OSWorld Python environment:

```bash
python examples/osworld.py \
  --osworld-repo /path/to/OSWorld \
  --vm /path/to/OSWorld/docker_vm_data/Ubuntu.qcow2 \
  --base-url https://api-staging.flashflame.ai/v1 \
  --model kimi-k3 \
  --task os/3ce045a0-877b-42aa-8d2c-b4a863336ab8 \
  --task os/28cc3b7e-b194-4bc9-8353-d04c0f4d56d2 \
  --task libreoffice_writer/0e47de2a-32e0-456c-a366-8c607ef7a9d2 \
  --max-steps 20 --max-tokens 4096 --api-retries 5 \
  --output-dir /path/to/runs/osworld-kimi-pilot \
  --prompt-key
```

The output directory must be new. Task paths are relative to
`evaluation_examples/examples/`, without `.json`. Repeat `--task` for additional
tasks. The Docker provider mounts the base image read-only and resets the guest
between tasks; it closes its own VM when the runner exits normally.

To continue an interrupted run, repeat its original command with `--resume` and
the same output directory, task list and inference settings. Stop the previous
runner first. Resume validates the saved protocol and preserves all recorded
task outcomes, including failures; it runs only tasks absent from `summary.json`.
Any partial directory for an unrecorded task is archived under
`interrupted_attempts/` before that task restarts. The original manifest is
preserved, and `continuation_manifest.json` records the new runner hash and
remaining tasks. This option does not retry previously recorded failures.

The observation is a screenshot at its original resolution. Desktop coordinates
are pixels; zoom coordinates use the framework's 0–1000 scale. Model commands
are restricted to literal PyAutoGUI calls and `time.sleep`, executed inside the
guest. `DONE` and `FAIL` end interaction. The evaluator and reference data are
not passed to the model.

The allowlist governs Python calls, while literal text can still be typed into a
GUI-opened guest terminal and executed there. Record this behavior when describing
the action interface. The student prompt prohibits evaluator, reference-answer,
host-file and API access.

## Results and validation

`summary.json` contains official `DesktopEnv.evaluate()` scores, errors, action
counts, latency and API token usage. A null score means setup/evaluation failed,
not an official zero. Each task directory includes `actions.jsonl`, numbered PNG
screenshots, the complete framework `trajectory.json`, and `result.txt` when
scoring succeeds. `environment.log` records VM setup; `run_manifest.json` records
the benchmark commit and inference settings.

Each model request retries transient API failures up to five times by default
(six attempts including the initial request). The existing exponential backoff
uses random jitter and caps each delay at 30 seconds. Retryable failures include
HTTP 408/429/500/502/503/504, connection failures and timeouts. Other errors fail
without retry. After retries are exhausted, the task records an error and the
runner continues to the next task. This does not automatically rerun whole tasks.
A recorded `inference_error` can invalidate performance interpretation even when the official
evaluator assigns the interrupted desktop a numeric score. Keep those errors
visible and rerun interrupted tasks after service recovery.

These three hand-selected tasks are a functionality pilot, not a full-benchmark
success rate. Network/account-dependent tasks need OSWorld's additional setup.

Run offline bridge tests without OSWorld, Docker, GPUs or credentials:

```bash
python -m pytest tests/test_osworld.py -q
```
