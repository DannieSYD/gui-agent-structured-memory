# GUI Agent Structured Memory

Structured working memory for GUI agents that must keep track of goals, observations, evidence, and recovery across long desktop tasks.

The project studies whether explicit task state and bounded working context improve task completion under a fixed model-call budget. It includes the implemented memory protocols, offline tests, native desktop runners, and the historical experiments used to diagnose their behavior.

Read the [project introduction in Chinese](docs/project_overview_zh.md) for the motivation, problem definition, approach, and current bottlenecks. The companion [Notion introduction](https://app.notion.com/p/425bb6284a4581d7a75bdc46ea0c1eaf) requires its own access permission.

## Research status

An early Calc T8 task-graph run produced a workbook that passed native grading while the agent exhausted its budget before closing its verification workflow. Later runs exposed stale evidence, operation ownership errors, and the cost of maintaining the protocol.

The completed Sol comparison contains 30 tasks per arm. Among the 20 pairs with valid native comparisons in that report, the baseline passed 12 and v7.2 passed 11, with no new passes and one regression. The remaining ten tasks have recorded grading limitations. These results do not demonstrate a reliable success-rate improvement, and prompts, tools, context, and ending policy changed together.

- [Experiment catalog and complete archive downloads](experiments/README.md)
- [Full comparison summary](runs/osexpert-sol-full-v1/summary.json)
- [Calc T8 task-graph analysis](runs/osexpert-calc-t8-graph-authority-analysis-v1/report.md)

## Repository map

| Path | Contents |
| --- | --- |
| `examples/desktop_structured_memory*.py` | Initial recursive task memory and evidence protocols |
| `examples/desktop_task_graph*.py` | Task-graph variants, ownership, evidence, and ending behavior |
| `examples/desktop_event_log.py` | Durable events and replayable checkpoints |
| `examples/desktop_working_context.py`, `desktop_graph*context*.py` | Bounded working views and request audit |
| `examples/desktop_memory_eval*.py`, `desktop_graph*eval.py`, `desktop_sol*.py` | Parameterized experiment runners |
| `openvlharness/` | Bundled OpenVLHarness runtime and the memory-governance integration |
| `tests/` | Offline regression tests and synthetic fixtures |
| `docs/` | Design notes, evaluation interpretation, and environment setup |
| `benchmarks/osexpert-long-horizon/` | Prepared task definitions and upstream provenance |
| `runs/` | Reviewable historical summaries, reports, diagnostics, and analysis scripts |
| `experiments/` | Per-file archive manifests, source provenance, and export validation |

## Install and test

Use Python 3.10 or newer in a virtual environment.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test,analysis,server]'
python -m pytest tests -q
```

The tests use synthetic screenshots and stub model transports. They need no model credentials, VM, or GPU. Optional backend checks are skipped when their dependencies are absent. The historical replay test is skipped when its raw archive is absent.

## Run a desktop experiment

Live evaluation requires the separately installed OSWorld environment, Docker/KVM, its Ubuntu image, task assets, and a provider credential. Start with [OSExpert setup](docs/osexpert.md) and the [v7.1 pilot guide](docs/desktop_graph_v7_1.md). Inspect runner arguments before starting a new episode.

```bash
python -m examples.desktop_memory_eval --help
python -m examples.desktop_graph_v7_eval --help
python -m examples.desktop_sol_pilot --help
```

Set credentials in process environment variables. Historical Kimi runners use `FLASHFLAME_API_KEY` and accept a configurable `--base-url`; Sol runners use `OPENAI_API_KEY`. A Moonshot-issued credential belongs with its Moonshot endpoint. See [model configuration](docs/models.md) for the runtime configuration conventions.

Create fresh output directories for new experiments. Historical launch scripts under `runs/` retain their original machine paths for provenance; the parameterized modules in `examples/` are the entry points for new runs. Raw archives can contain generated GUI commands and should be inspected as data.

## Historical artifacts

The complete experiment archive includes trajectories, screenshots, request audits, memory journals, input/reference caches, saved workbooks, reports, and source snapshots. Its approximately 8.4 GiB uncompressed source is stored as per-experiment assets on this private repository's `experiment-archive-2026-11-27` release. Small reports and summaries remain directly in Git.

```bash
python scripts/download_artifacts.py --experiment osexpert-calc-t8-graph-authority-b-v1
python scripts/download_artifacts.py --all
python scripts/verify_export.py
```

Downloads use an authenticated `gh` CLI and verify SHA-256. Each archive restores its original `runs/<experiment>/` layout. The [archive catalog](experiments/README.md) lists every included experiment, manifest, and asset.

## Origin and scope

This repository was extracted from the GUI structured-memory project in the OpenVLHarness workspace. It includes the experiment implementations and their dependency closure, the bundled runtime, all selected historical runs, and this project's documentation. Adjacent interface-training and harness–weight coevolution projects remain in their own workspace.

The [source manifest](experiments/source-manifest.json) records source and exported hashes, the upstream commit, and the selected modules/tests. MIT and third-party attributions are preserved in [LICENSE](LICENSE), [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md), and `LICENSES/`. OSWorld and benchmark datasets retain their upstream licenses and are installed or downloaded separately for new evaluations.
