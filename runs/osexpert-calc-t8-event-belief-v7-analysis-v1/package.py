"""Verify immutable evidence and package the v7 attempt and reviewed report.

Read-only with respect to benchmarks, artifacts, previous analyses, and sources.
No network, model requests, or environment replay.
"""
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import tarfile

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
RUNS = [PROJECT / 'runs/osexpert-calc-t8-event-belief-v7-v1']
BUNDLE = PROJECT / 'runs/osexpert-calc-t8-event-belief-v7-audit-v1.tar.gz'


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_receipt(path):
    receipt = read(path)
    root = Path(receipt['root'])
    actual = {str(p.relative_to(root)) for p in root.rglob('*') if p.is_file()}
    assert actual == set(receipt['files']), f'Inventory changed: {root.name}'
    for name, expected in receipt['files'].items():
        assert digest(root / name) == expected['sha256'], f'Changed: {root.name}/{name}'
    return {'root': str(root), 'files_verified': len(actual), 'all_unchanged': True}


def main():
    assert not BUNDLE.exists(), 'Do not overwrite an existing audit bundle'
    qa = read(HERE / 'qa.json')
    assert qa['passed'] and not qa['local_GPU'] and not qa['errors']
    report = read(HERE / 'report.json')
    assert report['complete']
    assert read(RUNS[0] / 'progress.json')['state'] == 'finished'
    receipts = sorted(HERE.glob('*.integrity-before.json')) + [HERE / 'new_raw_integrity_after.json']
    integrity = [verify_receipt(p) for p in receipts]
    validation = read(HERE / 'validation.json')
    for name, expected in validation['source_sha256'].items():
        assert digest(PROJECT / name) == expected, f'Validated source changed: {name}'
    for name, expected in validation['source_sha256'].items():
        assert digest(HERE / 'validated_sources' / name) == expected
    for run in RUNS:
        for name, expected in read(run / 'manifest.json')['source_sha256'].items():
            assert digest(run / 'source_snapshot' / name) == expected
    extras = [p for run in RUNS for p in [run.with_suffix('.job.json'), run.with_suffix('.log')]]
    prefix = b'sk-' + b'01M5G0P'
    scanned = 0
    for path in [p for root in RUNS + [HERE] for p in root.rglob('*')] + extras:
        assert not path.is_symlink(), f'Unexpected symlink: {path}'
        if not path.is_file() or '__pycache__' in path.parts or path.suffix == '.pyc':
            continue
        data = path.read_bytes()
        assert prefix not in data, 'Credential found in an artifact'
        if path.suffix == '.gz':
            assert prefix not in gzip.decompress(data), 'Credential found in compressed artifact'
        scanned += 1
    status = read(HERE / 'status.json')
    result=report['new_B'];workflow=report['workflow']['new_B']
    totals=result['known_provider_token_totals']
    status.update(state='complete', native_artifact_score=workflow['product_native_score'],
                  agent_status=result['summary']['status'],
                  workflow_correctly_ended=workflow['workflow_correctly_ended'],
                  valid_responses=result['valid_responses'], http_attempts=result['attempts'],
                  HTTP=result['HTTP'], unknown_usage_attempts=result['provider_usage_unknown_attempts'],
                  known_input_tokens=totals['input'], known_output_tokens=totals['output'],
                  known_all_attempts_tokens=totals['input']+totals['output'],
                  monitor_stopped=True, offline_browser_checks=len(qa['checks']),
                  offline_tests=validation['offline_tests'], old_results_unchanged=True,
                  files_scanned_for_key_prefix=scanned, raw_integrity_checks=integrity)
    (HERE / 'status.json').write_text(json.dumps(status, indent=2))
    # Avoid NSS / NIS user and group lookups on this shared host.
    tarfile.pwd = None
    tarfile.grp = None

    def include(info):
        if '__pycache__' in PurePosixPath(info.name).parts or info.name.endswith('.pyc'):
            return None
        info.uname = ''
        info.gname = ''
        return info

    with tarfile.open(BUNDLE, 'w:gz', compresslevel=6) as archive:
        for root in RUNS + [HERE] + extras:
            archive.add(root, arcname=root.name, filter=include)
    # Check every included raw file against its frozen evidence receipt.
    raw_checked = 0
    with tarfile.open(BUNDLE, 'r:gz') as archive:
        members = archive.getmembers()
        assert all(not m.issym() and not m.islnk() and not PurePosixPath(m.name).is_absolute()
                   and '..' not in PurePosixPath(m.name).parts for m in members)
        for path in [HERE / 'new_raw_integrity_after.json']:
            receipt = read(path)
            for name, expected in receipt['files'].items():
                data = archive.extractfile(Path(receipt['root']).name + '/' + name).read()
                assert hashlib.sha256(data).hexdigest() == expected['sha256']
                raw_checked += 1
    sha = digest(BUNDLE)
    BUNDLE.with_suffix('.gz.sha256').write_text(sha + '  ' + BUNDLE.name + '\n')
    result = {'bundle': str(BUNDLE), 'bytes': BUNDLE.stat().st_size, 'sha256': sha,
              'raw_files_verified_in_archive': raw_checked,
              'preserved_roots_verified': len(integrity), 'validated_sources_verified':len(validation['source_sha256']),
              'offline_browser_checks': len(qa['checks']), 'files_scanned': scanned}
    (HERE / 'bundle-verification.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result))


if __name__ == '__main__':
    main()
