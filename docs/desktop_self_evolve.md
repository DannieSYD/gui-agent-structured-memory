# Desktop self-evolution prototype

The prototype distills reusable GUI lessons from eight development trajectories,
checks their provenance and tool-contract claims, freezes a JSON library, and
retrieves general/application-specific lessons for new agent episodes. It uses
the existing MainAgent, image memory and desktop/zoom tools. No weights are
trained, no reference files enter the teacher or agent prompt, and no lessons
are updated from experiment results.

Run from this checkout with the environment described in [osexpert.md](osexpert.md).
Keep datasets, libraries, API logs and run directories outside the checkout.

## Inspect the original run

```bash
python -m examples.desktop_analysis /path/to/baseline --output-dir /path/to/analysis
```

This extracts a machine-readable failure inventory and CSV. Frozen result files
can be diagnosed with `examples.desktop_regrade`, using the OSWorld environment.
Gold-against-itself checks are only meaningful for metrics whose semantics permit
them; change-detection metrics need a different invariant.

## Distill and validate

```bash
python -m examples.desktop_evolve /path/to/baseline \
  --output-dir /path/to/library --prompt-key
```

Development task IDs are fixed in `DEVELOPMENT_TASKS`. The corpus omits images,
judges and gold answers, and never reads other task trajectories. Each lesson
must cite an actual development turn. `contract_evidence.json` records accepted
and rejected commands from the real validator. Review candidate claims against
these probes; reject contradictions before evaluation. To refine a rejected
candidate, pass `--refine-candidate /path/to/candidate/library.json` with a new
output directory. Preserve rejected candidates and their costs.

## Run the controlled comparison

```bash
python -m examples.desktop_experiment \
  --osworld-repo /path/to/OSWorld --vm /path/to/Ubuntu.qcow2 \
  --prepared /path/to/prepared-osexpert --library /path/to/library/library.json \
  --output-dir /path/to/paired-run --prompt-key
```

Both arms use Kimi K3, five additional API retries, 4096 output tokens, 50 desktop
steps and a 900-second rollout. A fixed randomized schedule pairs both arms on
each of all 30 tasks. Episodes reset VM state and isolate caches. Writer T7's
setup path is corrected identically; native scalar grading handles null expected
values without replacing metrics. Source/task/library hashes are recorded.

`comparison.json` separates the released set, a subset excluding five
grader/reference defects declared before evaluation, development tasks and transfer tasks.
Keep that exclusion list frozen; report later grader findings separately without
changing primary scores. The subset does not certify all remaining metrics. Read
valid-pair wins **and regressions**, infrastructure exclusions and elapsed time.
Do not compare percentages with different denominators as evidence of improvement.
The development split is retrospective; it is not an untouched external test.
`desktop_monitor` can deliver hourly comparisons to the existing Codex thread.

Generate the result report with `python -m examples.desktop_compare /path/to/paired-run`.
Keep experiment-specific, evidence-linked analysis in that run's optional
`diagnostic_notes.md`; the report includes it alongside statistics computed from
the recorded outcomes. Do not encode one run's results in the report generator.

```bash
python -m pytest tests/test_desktop_evolve.py tests/test_osworld.py -q
```

Tests run without a model endpoint, VM, API key or GPU. They check corpus
isolation, provenance, tool contracts, grading semantics and paired analysis.
