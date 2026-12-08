#!/usr/bin/env python3
"""Conservative release audit: approved paths in every reachable commit.

Not a secret scanner or a substitute for review. Future maintainers must update
this explicit allowlist when they intentionally add a public source file.
"""
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    '.gitignore', '.github/workflows/ci.yml', 'LICENSE', 'README.md',
    'CHANGELOG.md', 'CONTRIBUTING.md', 'SECURITY.md', 'snapshot.py',
    'install.command', 'tests/test_snapshot.py', 'docs/README.zh-CN.md',
    'docs/architecture.md', 'docs/release.md', 'scripts/audit-public.py',
    'scripts/pale-snapshot', 'uninstall.command', 'docs/validation.md',
    'scripts/validate-mac.sh', 'scripts/build-release.py', 'scripts/benchmark.py',
}
# A limited heuristic, intentionally not a guarantee of absence of secrets.
PATTERNS = [rb'gh[pousr]_[A-Za-z0-9]{30,}', rb'github_pat_[A-Za-z0-9_]{30,}',
            rb'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----']

def git(*args):
    return subprocess.check_output(['git', '-C', str(ROOT), *args])

def fail(message):
    print('AUDIT FAILED: ' + message, file=sys.stderr); sys.exit(1)

if git('status','--porcelain','--untracked-files=all').strip():
    fail('Commit or review outstanding changes first.')
commits = git('rev-list','--all').splitlines()
if not commits: fail('No commits.')
blobs = set()
for commit in commits:
    for entry in git('ls-tree','-r','-z',commit.decode()).split(b'\0'):
        if not entry: continue
        meta, name = entry.split(b'\t',1); mode, kind, oid = meta.split()
        path = name.decode('utf-8')
        if path not in ALLOWED: fail('Unapproved historical path in ' + commit.decode()[:12] + ': ' + repr(path))
        if kind != b'blob' or mode not in (b'100644',b'100755'): fail('Unexpected Git object type.')
        if oid in blobs: continue
        blobs.add(oid)
        data = git('cat-file','blob',oid.decode())
        if len(data)>256*1024 or b'\0' in data: fail('Unexpected large or binary blob: '+path)
        if any(re.search(p,data) for p in PATTERNS): fail('Possible credential in '+path)
print(f'PASS: {len(commits)} reachable commits, {len(blobs)} unique blobs; all paths allowlisted.')
print('Manual content review and license approval remain necessary.')
