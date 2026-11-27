"""Verify that imported files match the committed export provenance."""

import hashlib
import json
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / 'experiments/source-manifest.json').read_text())
    failures = []
    for entry in manifest['files']:
        path = root / entry['path']
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
            failures.append(entry['path'])
    if failures:
        raise SystemExit('Export checksum mismatch: ' + ', '.join(failures))
    print(f"Verified {len(manifest['files'])} imported files")


if __name__ == '__main__':
    main()
