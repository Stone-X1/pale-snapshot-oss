#!/usr/bin/env python3
"""Measure synthetic snapshot and restore costs, never read a real workspace."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

SCRIPT = Path(__file__).resolve().parents[1] / 'snapshot.py'


def manifest(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


def bytes_on_disk(root):
    return sum(p.stat().st_size for p in root.rglob('*') if p.is_file())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--files', type=int, default=250)
    p.add_argument('--bytes', type=int, default=4096)
    a = p.parse_args()
    if not 1 <= a.files <= 5000 or not 64 <= a.bytes <= 1048576 or a.files * a.bytes > 256*1024*1024:
        p.error('Synthetic workload must be between 1 and 5000 files and at most 256 MiB.')
    with tempfile.TemporaryDirectory(prefix='pale-benchmark-') as tmp:
        root = Path(tmp).resolve()
        source = root / 'source'
        source.mkdir()
        state = root / 'state'
        recovered = root / 'recovered'
        for i in range(a.files):
            text = ('# Synthetic note ' + str(i) + '\n').encode()
            seed = hashlib.sha256(str(i).encode()).hexdigest().encode()
            content = (text + seed * (a.bytes // len(seed) + 1))[:a.bytes]
            (source / f'note-{i:05d}.md').write_bytes(content)
        def run(*args):
            start = time.perf_counter()
            subprocess.run([sys.executable, str(SCRIPT), '--state', str(state), *map(str,args)],
                           check=True, stdout=subprocess.DEVNULL)
            return round(time.perf_counter()-start, 4)
        result = {'synthetic_files': a.files, 'bytes_per_file': a.bytes}
        result['initial_seconds'] = run('init', source)
        result['history_bytes_initial'] = bytes_on_disk(state/'history.git')
        result['unchanged_seconds'] = run('snapshot')
        status = json.loads((state/'status.json').read_text())
        if status['changed']: raise RuntimeError('Unchanged snapshot created an unexpected commit.')
        with (source/'note-00000.md').open('ab') as f: f.write(b'\nchanged\n')
        result['changed_seconds'] = run('snapshot')
        result['history_bytes_changed'] = bytes_on_disk(state/'history.git')
        result['restore_seconds'] = run('restore', '--to', recovered)
        result['exact_restore'] = manifest(source) == manifest(recovered)
        if not result['exact_restore']: raise RuntimeError('Synthetic recovery mismatch.')
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
