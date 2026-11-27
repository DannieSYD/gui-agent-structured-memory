# Experiment archive

This export includes 56 experiment directories and 55,220 archived files, compressed into 7.45 GiB. Source directories total approximately 8.4 GiB before compression. Sidecar logs and launch records are included in the corresponding archive.

The source records include completed, interrupted, unsuccessful, and preparation-only attempts. The `osexpert-calc-t8-rule-lesson-v1` directory records a prepared Moonshot replay whose model request never started because the credential was unavailable. It is not a completed experiment.

## Download

Authenticate the `gh` CLI with access to this private repository, then use the helper. Large archives are stored as numbered parts and automatically reassembled and verified.

```bash
python scripts/download_artifacts.py --experiment osexpert-calc-t8-graph-authority-b-v1
tar -xzf artifacts/osexpert-calc-t8-graph-authority-b-v1.tar.gz
python scripts/download_artifacts.py --all
```

Archives restore `runs/<experiment>/` and any original sidecar paths. Source snapshots, screenshots, exact requests, memory journals, saved results, and caches are preserved together. Embedded paths refer to the original environment. Historical integrity records describe that environment; archive hashes describe this exported copy.

## Catalog

| Experiment | Files | Compressed MiB | Per-file manifest |
| --- | ---: | ---: | --- |
| [osexpert-calc-t8-context-ab-analysis-v1](../runs/osexpert-calc-t8-context-ab-analysis-v1/report.md) | 26 | 0.64 | [SHA-256 records](manifests/osexpert-calc-t8-context-ab-analysis-v1.json) |
| [osexpert-calc-t8-context-ab-v1](../runs/osexpert-calc-t8-context-ab-v1/summary.json) | 1,562 | 73.93 | [SHA-256 records](manifests/osexpert-calc-t8-context-ab-v1.json) |
| [osexpert-calc-t8-event-belief-v7-analysis-v1](../runs/osexpert-calc-t8-event-belief-v7-analysis-v1/report.md) | 45 | 1.00 | [SHA-256 records](manifests/osexpert-calc-t8-event-belief-v7-analysis-v1.json) |
| [osexpert-calc-t8-event-belief-v7-v1](../runs/osexpert-calc-t8-event-belief-v7-v1/summary.json) | 620 | 36.28 | [SHA-256 records](manifests/osexpert-calc-t8-event-belief-v7-v1.json) |
| [osexpert-calc-t8-graph-authority-analysis-v1](../runs/osexpert-calc-t8-graph-authority-analysis-v1/report.md) | 36 | 1.14 | [SHA-256 records](manifests/osexpert-calc-t8-graph-authority-analysis-v1.json) |
| [osexpert-calc-t8-graph-authority-b-v1](../runs/osexpert-calc-t8-graph-authority-b-v1/summary.json) | 961 | 26.79 | [SHA-256 records](manifests/osexpert-calc-t8-graph-authority-b-v1.json) |
| [osexpert-calc-t8-graph-usability-analysis-v1](../runs/osexpert-calc-t8-graph-usability-analysis-v1/report.md) | 87 | 1.07 | [SHA-256 records](manifests/osexpert-calc-t8-graph-usability-analysis-v1.json) |
| `osexpert-calc-t8-graph-usability-b-v1` | 198 | 1.82 | [SHA-256 records](manifests/osexpert-calc-t8-graph-usability-b-v1.json) |
| [osexpert-calc-t8-graph-usability-b-v2](../runs/osexpert-calc-t8-graph-usability-b-v2/summary.json) | 788 | 20.67 | [SHA-256 records](manifests/osexpert-calc-t8-graph-usability-b-v2.json) |
| `osexpert-calc-t8-rule-lesson-v1` | 9 | 0.02 | [SHA-256 records](manifests/osexpert-calc-t8-rule-lesson-v1.json) |
| [osexpert-calc-t8-structured-memory-analysis-v1](../runs/osexpert-calc-t8-structured-memory-analysis-v1/report.md) | 10 | 0.95 | [SHA-256 records](manifests/osexpert-calc-t8-structured-memory-analysis-v1.json) |
| `osexpert-calc-t8-structured-memory-analysis-v2` | 6 | 0.03 | [SHA-256 records](manifests/osexpert-calc-t8-structured-memory-analysis-v2.json) |
| `osexpert-calc-t8-structured-memory-analysis-v2-recovery-v1` | 4 | 0.01 | [SHA-256 records](manifests/osexpert-calc-t8-structured-memory-analysis-v2-recovery-v1.json) |
| [osexpert-calc-t8-structured-memory-analysis-v2_2-v1](../runs/osexpert-calc-t8-structured-memory-analysis-v2_2-v1/report.md) | 14 | 0.96 | [SHA-256 records](manifests/osexpert-calc-t8-structured-memory-analysis-v2_2-v1.json) |
| [osexpert-calc-t8-structured-memory-analysis-v3-scopeguard-v1](../runs/osexpert-calc-t8-structured-memory-analysis-v3-scopeguard-v1/report.md) | 23 | 1.05 | [SHA-256 records](manifests/osexpert-calc-t8-structured-memory-analysis-v3-scopeguard-v1.json) |
| [osexpert-calc-t8-structured-memory-analysis-v4-sufficiency-v1](../runs/osexpert-calc-t8-structured-memory-analysis-v4-sufficiency-v1/report.md) | 25 | 0.97 | [SHA-256 records](manifests/osexpert-calc-t8-structured-memory-analysis-v4-sufficiency-v1.json) |
| [osexpert-calc-t8-structured-memory-v1](../runs/osexpert-calc-t8-structured-memory-v1/summary.json) | 198 | 15.23 | [SHA-256 records](manifests/osexpert-calc-t8-structured-memory-v1.json) |
| [osexpert-calc-t8-structured-memory-v2](../runs/osexpert-calc-t8-structured-memory-v2/summary.json) | 52 | 0.28 | [SHA-256 records](manifests/osexpert-calc-t8-structured-memory-v2.json) |
| [osexpert-calc-t8-structured-memory-v2-rpm-recovery-v1](../runs/osexpert-calc-t8-structured-memory-v2-rpm-recovery-v1/summary.json) | 75 | 0.24 | [SHA-256 records](manifests/osexpert-calc-t8-structured-memory-v2-rpm-recovery-v1.json) |
| [osexpert-calc-t8-structured-memory-v2_2-v1](../runs/osexpert-calc-t8-structured-memory-v2_2-v1/summary.json) | 283 | 15.38 | [SHA-256 records](manifests/osexpert-calc-t8-structured-memory-v2_2-v1.json) |
| [osexpert-calc-t8-structured-memory-v3-scopeguard-v1](../runs/osexpert-calc-t8-structured-memory-v3-scopeguard-v1/summary.json) | 252 | 18.83 | [SHA-256 records](manifests/osexpert-calc-t8-structured-memory-v3-scopeguard-v1.json) |
| [osexpert-calc-t8-structured-memory-v4-sufficiency-v1](../runs/osexpert-calc-t8-structured-memory-v4-sufficiency-v1/summary.json) | 209 | 11.83 | [SHA-256 records](manifests/osexpert-calc-t8-structured-memory-v4-sufficiency-v1.json) |
| [osexpert-error-analysis-v1](../runs/osexpert-error-analysis-v1/report.md) | 94 | 91.33 | [SHA-256 records](manifests/osexpert-error-analysis-v1.json) |
| [osexpert-infra-recovery-baseline-v1](../runs/osexpert-infra-recovery-baseline-v1/summary.json) | 115 | 23.03 | [SHA-256 records](manifests/osexpert-infra-recovery-baseline-v1.json) |
| [osexpert-infra-recovery-baseline-v2](../runs/osexpert-infra-recovery-baseline-v2/summary.json) | 298 | 138.37 | [SHA-256 records](manifests/osexpert-infra-recovery-baseline-v2.json) |
| [osexpert-long-horizon-kimi-baseline-v1](../runs/osexpert-long-horizon-kimi-baseline-v1/summary.json) | 632 | 294.08 | [SHA-256 records](manifests/osexpert-long-horizon-kimi-baseline-v1.json) |
| [osexpert-self-evolve-paired-v1](../runs/osexpert-self-evolve-paired-v1/summary.json) | 1,777 | 855.23 | [SHA-256 records](manifests/osexpert-self-evolve-paired-v1.json) |
| `osexpert-sol-calc-t4-diagnosis-v1` | 27 | 3.10 | [SHA-256 records](manifests/osexpert-sol-calc-t4-diagnosis-v1.json) |
| [osexpert-sol-full-v1](../runs/osexpert-sol-full-v1/summary.json) | 17,036 | 3080.76 | [SHA-256 records](manifests/osexpert-sol-full-v1.json) |
| [osexpert-sol-harness-reliability-v1](../runs/osexpert-sol-harness-reliability-v1/summary.json) | 9,452 | 905.01 | [SHA-256 records](manifests/osexpert-sol-harness-reliability-v1.json) |
| `osexpert-sol-harness-reliability-v1-analysis` | 3 | 0.02 | [SHA-256 records](manifests/osexpert-sol-harness-reliability-v1-analysis.json) |
| [osexpert-sol-harness-repair-v2](../runs/osexpert-sol-harness-repair-v2/summary.json) | 1,733 | 153.44 | [SHA-256 records](manifests/osexpert-sol-harness-repair-v2.json) |
| `osexpert-sol-harness-repair-v2-analysis` | 2 | 0.00 | [SHA-256 records](manifests/osexpert-sol-harness-repair-v2-analysis.json) |
| [osexpert-sol-harness-repair-v3](../runs/osexpert-sol-harness-repair-v3/summary.json) | 5,535 | 508.75 | [SHA-256 records](manifests/osexpert-sol-harness-repair-v3.json) |
| `osexpert-sol-harness-repair-v3-analysis` | 5 | 0.01 | [SHA-256 records](manifests/osexpert-sol-harness-repair-v3-analysis.json) |
| [osexpert-sol-harness-repair-v4](../runs/osexpert-sol-harness-repair-v4/summary.json) | 2,215 | 155.43 | [SHA-256 records](manifests/osexpert-sol-harness-repair-v4.json) |
| `osexpert-sol-harness-repair-v4-analysis` | 11 | 0.20 | [SHA-256 records](manifests/osexpert-sol-harness-repair-v4-analysis.json) |
| [osexpert-sol-harness-repair-v5](../runs/osexpert-sol-harness-repair-v5/summary.json) | 1,850 | 116.91 | [SHA-256 records](manifests/osexpert-sol-harness-repair-v5.json) |
| `osexpert-sol-harness-repair-v5-analysis` | 5 | 0.02 | [SHA-256 records](manifests/osexpert-sol-harness-repair-v5-analysis.json) |
| `osexpert-sol-plain-control-analysis-v1` | 2 | 0.17 | [SHA-256 records](manifests/osexpert-sol-plain-control-analysis-v1.json) |
| [osexpert-sol-plain-control-v1](../runs/osexpert-sol-plain-control-v1/summary.json) | 285 | 223.93 | [SHA-256 records](manifests/osexpert-sol-plain-control-v1.json) |
| `osexpert-sol-v7_1-pilot-analysis-v1` | 37 | 68.92 | [SHA-256 records](manifests/osexpert-sol-v7_1-pilot-analysis-v1.json) |
| [osexpert-sol-v7_1-pilot-v1](../runs/osexpert-sol-v7_1-pilot-v1/summary.json) | 2,432 | 313.64 | [SHA-256 records](manifests/osexpert-sol-v7_1-pilot-v1.json) |
| `osexpert-sol-v7_2-calc-t4-analysis-v1` | 2 | 0.17 | [SHA-256 records](manifests/osexpert-sol-v7_2-calc-t4-analysis-v1.json) |
| [osexpert-sol-v7_2-calc-t4-v1](../runs/osexpert-sol-v7_2-calc-t4-v1/summary.json) | 537 | 23.99 | [SHA-256 records](manifests/osexpert-sol-v7_2-calc-t4-v1.json) |
| `osexpert-sol-v7_2-evidence-compact-writer-t2-analysis-v1` | 2 | 0.00 | [SHA-256 records](manifests/osexpert-sol-v7_2-evidence-compact-writer-t2-analysis-v1.json) |
| [osexpert-sol-v7_2-evidence-compact-writer-t2-v1](../runs/osexpert-sol-v7_2-evidence-compact-writer-t2-v1/summary.json) | 713 | 55.47 | [SHA-256 records](manifests/osexpert-sol-v7_2-evidence-compact-writer-t2-v1.json) |
| `osexpert-sol-v7_2-evidence-views-writer-t2-analysis-v1` | 4 | 0.01 | [SHA-256 records](manifests/osexpert-sol-v7_2-evidence-views-writer-t2-analysis-v1.json) |
| [osexpert-sol-v7_2-evidence-views-writer-t2-v1](../runs/osexpert-sol-v7_2-evidence-views-writer-t2-v1/summary.json) | 670 | 52.62 | [SHA-256 records](manifests/osexpert-sol-v7_2-evidence-views-writer-t2-v1.json) |
| `osexpert-sol-v7_2-evidence-writer-t2-analysis-v1` | 2 | 0.00 | [SHA-256 records](manifests/osexpert-sol-v7_2-evidence-writer-t2-analysis-v1.json) |
| [osexpert-sol-v7_2-evidence-writer-t2-v1](../runs/osexpert-sol-v7_2-evidence-writer-t2-v1/summary.json) | 712 | 66.91 | [SHA-256 records](manifests/osexpert-sol-v7_2-evidence-writer-t2-v1.json) |
| `osexpert-sol-v7_2-nav-writer-t2-analysis-v1` | 4 | 0.01 | [SHA-256 records](manifests/osexpert-sol-v7_2-nav-writer-t2-analysis-v1.json) |
| [osexpert-sol-v7_2-nav-writer-t2-v1](../runs/osexpert-sol-v7_2-nav-writer-t2-v1/summary.json) | 673 | 59.36 | [SHA-256 records](manifests/osexpert-sol-v7_2-nav-writer-t2-v1.json) |
| [osexpert-sol-v7_2-nav-writer-t2-v1.initialization-error](../runs/osexpert-sol-v7_2-nav-writer-t2-v1.initialization-error/summary.json) | 66 | 1.81 | [SHA-256 records](manifests/osexpert-sol-v7_2-nav-writer-t2-v1.initialization-error.json) |
| `osexpert-sol-writer-t2-factorial-v1` | 2,797 | 203.54 | [SHA-256 records](manifests/osexpert-sol-writer-t2-factorial-v1.json) |
| `osexpert-sol-writer-t2-factorial-v1-analysis` | 9 | 0.04 | [SHA-256 records](manifests/osexpert-sol-writer-t2-factorial-v1-analysis.json) |

## Provenance

[Source provenance](source-manifest.json) records imported implementation files and their original/exported hashes. [Artifact metadata](artifact-manifest.json) records release assets and compressed-archive hashes. [Redaction metadata](redaction-report.json) records any credential-like strings removed without including their values.

## Offline validation

The standalone package was installed into an isolated Python 3.12 environment. The existing offline suite completed with 521 passed and 9 skipped tests, plus 339 successful subtests. Skips cover optional dependencies and historical raw-data replay. Syntax/undefined-name lint passed. Full release hashes and remote file sizes are verified during publication.
