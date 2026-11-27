# Repository Guidelines

## Project structure

`examples/` contains the structured-memory protocols and desktop runners. `openvlharness/` contains the bundled runtime. `tests/` holds offline regression tests. `docs/` explains the design and experiments. `runs/` and `experiments/` preserve historical summaries and artifact provenance.

## Development commands

Use Python 3.10+ and a virtual environment. Install with `python -m pip install -e '.[test,analysis,server]'`. Run `python -m pytest tests -q` for offline validation. Match the original syntax checks with `ruff check --isolated --select E9,F63,F7,F82 .`.

Live runs require a separately configured OSWorld installation, Docker/KVM, and provider credentials. Use a fresh output directory and the parameterized `examples` modules. The preserved launch scripts in historical run directories contain their original environment paths.

## Coding and testing

Use four-space indentation and follow nearby Python naming and typing conventions. Preserve the offline fixture in `tests/conftest.py`. Tests should use synthetic observations and stub transports. Add regression coverage when changing evidence freshness, graph state transitions, action ownership, or termination behavior.

## Research records

Keep native grading, model verification, and normal task termination distinct. Report protocol and prompt differences in comparisons. Preserve historical manifests, summaries, and hashes. Store new run outputs outside committed source files. Full raw artifacts are available through the release catalog in `experiments/README.md`.

## Credentials and licensing

Keep API keys in process environment variables. Never commit credential files, VM disks, or model weights. Preserve the bundled runtime's upstream attribution and third-party licenses when modifying it. Inspect generated commands as data rather than executing archived trajectories.
