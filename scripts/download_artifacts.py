"""Download and verify the repository's historical experiment release assets."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    checksum = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(chunk)
    return checksum.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--all', action='store_true')
    choice.add_argument('--experiment', action='append', help='Exact name from experiments/README.md')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'artifacts')
    args = parser.parse_args()
    manifest = json.loads((ROOT / 'experiments/artifact-manifest.json').read_text())
    assets = manifest['assets']
    wanted = set(args.experiment or [])
    unknown = wanted - {entry['experiment'] for entry in assets}
    if unknown:
        parser.error('Unknown experiments: ' + ', '.join(sorted(unknown)))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for entry in assets:
        if not args.all and entry['experiment'] not in wanted:
            continue
        path = args.output_dir / entry['asset']
        if path.exists() and path.stat().st_size == entry['bytes'] and digest(path) == entry['sha256']:
            print(f'Verified {path}')
            continue
        parts = entry.get('parts', [entry])
        for part in parts:
            part_path = args.output_dir / part['asset']
            if not (part_path.exists() and part_path.stat().st_size == part['bytes']
                    and digest(part_path) == part['sha256']):
                subprocess.run(['gh', 'release', 'download', manifest['release'], '--repo', manifest['repository'],
                                '--pattern', part['asset'], '--dir', str(args.output_dir), '--clobber'], check=True)
            if part_path.stat().st_size != part['bytes'] or digest(part_path) != part['sha256']:
                raise RuntimeError(f'Archive integrity check failed: {part_path}')
        if entry.get('parts'):
            temporary = path.with_suffix(path.suffix + '.assembling')
            with temporary.open('wb') as output:
                for part in parts:
                    with (args.output_dir / part['asset']).open('rb') as source:
                        for chunk in iter(lambda: source.read(1024 * 1024), b''):
                            output.write(chunk)
            temporary.replace(path)
        if path.stat().st_size != entry['bytes'] or digest(path) != entry['sha256']:
            raise RuntimeError(f'Archive integrity check failed: {path}')
        print(f'Verified {path}')


if __name__ == '__main__':
    main()
