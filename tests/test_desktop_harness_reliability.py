from examples.desktop_harness_reliability import TASKS, paired_results
from examples.desktop_evolve import DEVELOPMENT_TASKS


def test_pairs_keep_repeats_and_exclude_infrastructure_errors():
    rows = [{'task': 'x', 'repeat': repeat, 'arm': arm, 'status': 'completed', 'score': score}
            for repeat, arm, score in [(1, 'old', 0), (1, 'new', 1), (2, 'old', 1), (2, 'new', 0)]]
    rows += [{'task': 'x', 'repeat': 3, 'arm': 'old', 'status': 'api_error', 'score': 0},
             {'task': 'x', 'repeat': 3, 'arm': 'new', 'status': 'completed', 'score': 1}]
    report = paired_results(rows)
    assert (report['valid_pairs'], report['new_passes'], report['regressions']) == (2, 1, 1)
    assert {p['repeat'] for p in report['pairs']} == {1, 2}


def test_transfer_tasks_exclude_both_experience_source_sets():
    assert not set(TASKS) & (set(DEVELOPMENT_TASKS) | {'libreoffice_writer/libreoffice_writer_T2'})
