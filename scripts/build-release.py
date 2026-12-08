#!/usr/bin/env python3
"""Create a checked source archive of the clean, audited HEAD only."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(['git', '-C', str(ROOT), *args])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', required=True, type=Path, help='New directory outside source repository')
    a = p.parse_args()
    out = a.out.expanduser().resolve()
    if out == ROOT or ROOT in out.parents or out.exists():
        raise SystemExit('Output must be a new directory outside the source repository.')
    subprocess.run([sys.executable, str(ROOT / 'scripts/audit-public.py')], check=True)
    git('fsck', '--full')
    version = subprocess.check_output([sys.executable, str(ROOT / 'snapshot.py'), '--version'], text=True).strip()
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        raise SystemExit('Unexpected version.')
    commit = git('rev-parse', 'HEAD').decode().strip()
    name = f'pale-snapshot-{version}-{commit[:12]}'
    prefix = name + '/'
    out.mkdir(mode=0o700, parents=True)
    path = out / (name + '.zip')
    with path.open('xb') as f:
        subprocess.run(['git', '-C', str(ROOT), 'archive', '--format=zip', '--prefix=' + prefix, commit], stdout=f, check=True)
    expected = {prefix + x.decode('utf-8') for x in git('ls-tree', '-r', '--name-only', '-z', commit).split(b'\0') if x}
    with zipfile.ZipFile(path) as z:
        actual = [x.filename for x in z.infolist() if not x.is_dir()]
        if set(actual) != expected or len(actual) != len(expected) or z.testzip() is not None:
            raise SystemExit('Archive verification failed; do not publish.')
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    (out / 'SHA256SUMS').write_text(checksum + '  ' + path.name + '\n', encoding='ascii')
    print('Verified source archive:', path)
    print('Commit:', commit)
    print('SHA-256:', checksum)


if __name__ == '__main__':
    main()
