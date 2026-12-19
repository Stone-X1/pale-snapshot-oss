#!/usr/bin/env python3
"""Independent, byte-preserving Git snapshots for Markdown workspaces."""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import errno
import io
import shutil
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import sys
import tempfile
import unicodedata

VERSION = '0.2.0'
DEFAULT = (Path.home() / 'Library/Application Support/PALE Snapshot/default' if sys.platform == 'darwin'
           else Path.home() / '.local/share/pale-snapshot/default')
EXCLUDED = {'.git', '.obsidian', '.trash', '.ds_store'}
SAFE_PATH = '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'
MAX_GITHUB_BLOB = 100 * 1024 * 1024
MAX_LOG = 256 * 1024
STALE_SECONDS = 90 * 60


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def run(args, *, env=None, data=None, stdin=None, stdout=subprocess.PIPE, check=True, timeout=180):
    p = subprocess.run([str(x) for x in args], input=data, stdin=stdin, stdout=stdout,
                       stderr=subprocess.PIPE, env=env, timeout=timeout)
    if check and p.returncode:
        raise RuntimeError(f'{Path(str(args[0])).name} failed ({p.returncode}): '
                           + p.stderr.decode('utf-8', 'replace')[-500:].strip())
    return p


def output(p):
    return p.stdout.decode('utf-8', 'strict').strip()


def git_env(extra=None):
    e = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    e.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
             GIT_TERMINAL_PROMPT='0', GIT_CONFIG_SYSTEM=os.devnull,
             PATH=SAFE_PATH + ':' + e.get('PATH', ''))
    if extra:
        e.update(extra)
    return e


def git(repo, *args, index=None, **kwargs):
    e = git_env({'GIT_INDEX_FILE': str(index)} if index is not None else None)
    return run(['git', '--git-dir', repo, '-c', 'core.hooksPath=/dev/null', *args], env=e, **kwargs)


def atom_json(path, obj):
    fd, tmp = tempfile.mkstemp(prefix='.tmp-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
            f.write('\n'); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def read_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        if default is not None: return default
        raise RuntimeError('Not initialized. Run init first.') from None


def within(a, b):
    return a == b or b in a.parents


def state_path(raw):
    p = Path(raw).expanduser().resolve()
    if p == Path.home() or p == Path('/'):
        raise RuntimeError('Choose a dedicated state directory.')
    return p


@contextlib.contextmanager
def lock(state):
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    st = state.stat()
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise RuntimeError('State directory must be owned by you and mode 0700.')
    with (state / 'lock').open('a') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def identity(st):
    return [st.st_dev, st.st_ino]


def signature(st):
    return (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def select_source(raw, state):
    p = Path(raw).expanduser().resolve(strict=True)
    if not p.is_dir() or p in (Path.home(), Path('/')) or within(p, state) or within(state, p):
        raise RuntimeError('Choose a dedicated source folder disjoint from state.')
    return p


def excluded(name):
    return name.casefold() in EXCLUDED or name.startswith('._')


def check_local_file(name, st):
    if name.endswith('.icloud') or getattr(st, 'st_flags', 0) & getattr(stat, 'SF_DATALESS', 0):
        raise RuntimeError('Undownloaded cloud placeholder; download files first.')
    if not stat.S_ISREG(st.st_mode):
        raise RuntimeError('Symlink or non-regular file encountered; snapshot refused.')


def scan(root_fd, repo=None):
    """Descriptor-relative traversal; no links followed, no working-tree Git filters."""
    records = {}
    blobs = []
    names = set()
    def visit(fd, prefix):
        before = signature(os.fstat(fd))
        for name in sorted(os.listdir(fd)):
            if excluded(name): continue
            rel = prefix + (name,)
            key = unicodedata.normalize('NFC', '/'.join(rel)).casefold()
            if key in names: raise RuntimeError('Case/Unicode-colliding paths; snapshot refused.')
            names.add(key)
            st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISDIR(st.st_mode):
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                try:
                    if signature(os.fstat(child)) != signature(st): raise RuntimeError('Directory changed during scan.')
                    visit(child, rel)
                finally: os.close(child)
                continue
            check_local_file(name, st)
            sig = signature(st)
            records[rel] = sig
            if repo is not None:
                handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                with os.fdopen(handle, 'rb') as f:
                    if signature(os.fstat(f.fileno())) != sig: raise RuntimeError('File changed during scan.')
                    oid = output(git(repo, 'hash-object', '-w', '--stdin', stdin=f))
                    if signature(os.fstat(f.fileno())) != sig: raise RuntimeError('File changed during scan.')
                mode = '100755' if st.st_mode & stat.S_IXUSR else '100644'
                path = b'workspace/' + b'/'.join(os.fsencode(part) for part in rel)
                blobs.append(mode.encode() + b' ' + oid.encode() + b'\t' + path + b'\0')
        if signature(os.fstat(fd)) != before: raise RuntimeError('Directory changed during scan.')
    visit(root_fd, ())
    if not any(parts[-1].lower().endswith('.md') for parts in records):
        raise RuntimeError('No Markdown notes; refusing empty or wrong source.')
    return records, blobs


def init_repo(repo):
    if not repo.exists():
        run(['git', 'init', '--bare', '--initial-branch=main', repo], env=git_env())
    if output(git(repo, 'rev-parse', '--is-bare-repository')) != 'true':
        raise RuntimeError('Expected independent bare history repository.')
    for key, value in {'user.name': 'PALE Snapshot', 'user.email': 'snapshot@localhost',
                       'commit.gpgsign': 'false', 'tag.gpgsign': 'false'}.items():
        git(repo, 'config', '--local', key, value)


def head(repo):
    p = git(repo, 'rev-parse', '--verify', 'refs/heads/main', check=False)
    return output(p) if p.returncode == 0 else None


def capture(state, cfg, message=None):
    repo = state / 'history.git'
    status = read_json(state / 'status.json', {})
    previous = status.get('commit')
    if previous and (not repo.is_dir() or head(repo) is None or
                     git(repo, 'merge-base', '--is-ancestor', previous, 'refs/heads/main', check=False).returncode):
        raise RuntimeError('Previously recorded history is missing or incompatible; recover the state before retrying.')
    init_repo(repo)
    source = Path(cfg['source'])
    if select_source(source, state) != source: raise RuntimeError('Source path changed; rebind required.')
    fd = os.open(source, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if identity(os.fstat(fd)) != cfg['identity']: raise RuntimeError('Source folder identity changed.')
        records, entries = scan(fd, repo)
        check, _ = scan(fd)
        if records != check or identity(source.lstat()) != cfg['identity']:
            raise RuntimeError('Source changed during capture; retry next run.')
    finally: os.close(fd)
    # A fresh index ensures deleted files never linger, and partial failures do not
    # alter the published snapshot. hash-object uses exact input bytes, not filters.
    with tempfile.TemporaryDirectory(prefix='index-', dir=state) as tmp:
        index = Path(tmp) / 'index'
        git(repo, 'read-tree', '--empty', index=index)
        git(repo, 'update-index', '-z', '--index-info', index=index, data=b''.join(entries))
        tree = output(git(repo, 'write-tree', index=index))
    old = head(repo)
    if old and output(git(repo, 'rev-parse', old + '^{tree}')) == tree:
        return old, len(records), False
    args = ['commit-tree', tree, '-m', message or 'Snapshot ' + now()]
    if old: args.extend(['-p', old])
    new = output(git(repo, *args))
    git(repo, 'update-ref', 'refs/heads/main', new, old or '0' * len(new))
    return new, len(records), True


def gh(*args, **kwargs):
    e = dict(os.environ, GH_HOST='github.com', GH_PROMPT_DISABLED='1', PATH=SAFE_PATH + ':' + os.environ.get('PATH', ''))
    return run(['gh', *args], env=e, **kwargs)


def remote_info(name):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+', name) or name.split('/')[1] in ('.', '..'): raise RuntimeError('Use owner/repository.')
    info = json.loads(output(gh('repo', 'view', name, '--json', 'id,nameWithOwner,isPrivate,visibility,isEmpty')))
    if info['visibility'] != 'PRIVATE' or not info['isPrivate'] or info['nameWithOwner'].casefold() != name.casefold():
        raise RuntimeError('Backup destination is not the expected PRIVATE repository.')
    return info


def remote_url(name):
    return 'https://github.com/' + name + '.git'


def remote_git_args():
    return ['-c', 'credential.helper=', '-c', 'credential.helper=!gh auth git-credential',
            '-c', 'http.followRedirects=false']


def reconnect_check(state, previous, info):
    """Only reconnect the same previously enrolled remote, with compatible main."""
    if previous is None or previous['id'] != info['id']:
        raise RuntimeError('Nonempty remote is not a previously enrolled backup repository.')
    repo = state / 'history.git'
    refs = output(git(repo, *remote_git_args(), 'ls-remote', '--heads',
                      remote_url(info['nameWithOwner'])))
    rows = [line.split() for line in refs.splitlines()]
    if len(rows) != 1 or len(rows[0]) != 2 or rows[0][1] != 'refs/heads/main':
        raise RuntimeError('Expected exactly one remote main branch.')
    remote_head = rows[0][0]
    if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', remote_head):
        raise RuntimeError('Invalid remote commit identifier.')
    if git(repo, 'merge-base', '--is-ancestor', remote_head, 'refs/heads/main',
           check=False).returncode:
        raise RuntimeError('Remote history is not an ancestor of local main. Recover separately; never force push.')


def push(state, cfg):
    remote = cfg.get('remote')
    if remote is None: return 'disabled'
    info = remote_info(remote['name'])
    if info['id'] != remote['id']: raise RuntimeError('Remote identity changed; upload refused.')
    repo = state / 'history.git'
    # A single oversize blob in historical commits can block the first upload.
    ids = git(repo, 'rev-list', '--objects', '--no-object-names', '--all').stdout
    meta = git(repo, 'cat-file', '--batch-check=%(objecttype) %(objectsize)', data=ids).stdout
    for row in meta.splitlines():
        kind, size = row.split()
        if kind == b'blob' and int(size) > MAX_GITHUB_BLOB:
            raise RuntimeError('GitHub size limit exceeded in history; local snapshot preserved.')
    git(repo, *remote_git_args(), 'push', '--porcelain', remote_url(remote['name']),
        'refs/heads/main:refs/heads/main', '--tags', timeout=300)
    return 'ok'


def notify(status, kind):
    key = kind + '_failures'
    status[key] = status.get(key, 0) + 1
    if sys.platform != 'darwin' or os.environ.get('PALE_SNAPSHOT_AGENT') != '1' or status[key] < 3:
        return
    sent = status.get(kind + '_notified')
    if sent and age_seconds(sent) < 86400:
        return
    message = ('Local snapshots are failing. Run PALE Snapshot doctor.'
               if kind == 'local' else 'Cloud uploads are failing. Local history is preserved.')
    try:
        result = run(['osascript', '-e', 'display notification "' + message +
                      '" with title "PALE Snapshot"'], timeout=10, check=False)
        if result.returncode == 0:
            status[kind + '_notified'] = now()
    except (OSError, subprocess.SubprocessError):
        pass


def age_seconds(value):
    if not value:
        return float('inf')
    try:
        return max(0, (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(value)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return float('inf')


def snapshot(state, cfg, message=None, tag=None, captured=None):
    status = read_json(state / 'status.json', {})
    status['last_attempt'] = now()
    try:
        commit, count, changed = captured if captured is not None else capture(state, cfg, message)
        if tag:
            git(state / 'history.git', 'tag', '--', tag, commit)
    except Exception as e:
        status.update(local='error', local_error=str(e)); notify(status, 'local')
        atom_json(state / 'status.json', status); raise
    status.update(local='ok', local_error=None, last_local_success=now(), commit=commit, files=count, changed=changed, local_failures=0)
    if os.environ.get('PALE_SNAPSHOT_AGENT') == '1':
        status['last_agent_success'] = now()
        status['agent_version'] = VERSION
    atom_json(state / 'status.json', status)
    try:
        status['cloud'] = push(state, cfg); status['cloud_error'] = None; status['cloud_failures'] = 0
        if status['cloud'] == 'ok': status['last_cloud_success'] = now(); status['cloud_commit'] = commit
    except Exception as e:
        status.update(cloud='error', cloud_error=str(e)); notify(status, 'cloud'); atom_json(state / 'status.json', status)
        print('Local snapshot saved; cloud upload failed.', file=sys.stderr); return 2
    atom_json(state / 'status.json', status)
    print(f'{commit[:12]} {count} files; {"changed" if changed else "unchanged"}; cloud={status["cloud"]}')
    return 0


def publish_new_directory(staged, dest):
    """Only publish using the filesystem's atomic no-replace operation."""
    abi = {'darwin': ('renameatx_np', 0x00000004),  # RENAME_EXCL
           'linux': ('renameat2', 1)}                # RENAME_NOREPLACE
    name, flags = abi.get(sys.platform, (None, None))
    fn = getattr(ctypes.CDLL(None, use_errno=True), name, None) if name else None
    if fn is None:
        raise RuntimeError('Atomic no-overwrite restore is unavailable on this platform.')
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    with contextlib.ExitStack() as stack:
        src_fd = os.open(staged.parent, os.O_RDONLY | os.O_DIRECTORY)
        stack.callback(os.close, src_fd)
        dst_fd = os.open(dest.parent, os.O_RDONLY | os.O_DIRECTORY)
        stack.callback(os.close, dst_fd)
        if fn(src_fd, os.fsencode(staged.name), dst_fd, os.fsencode(dest.name), flags) != 0:
            err = ctypes.get_errno()
            if err in (errno.EEXIST, errno.ENOTEMPTY):
                raise FileExistsError('Recovery destination is already occupied; nothing replaced.')
            if err in (errno.ENOSYS, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EINVAL):
                raise RuntimeError('Filesystem does not support atomic no-overwrite restore.')
            raise OSError(err, os.strerror(err))


def verify_staged_blob(path, oid):
    algorithm = {40: 'sha1', 64: 'sha256'}.get(len(oid))
    if not algorithm:
        raise RuntimeError('Unsupported Git object ID.')
    with path.open('rb') as f:
        h = hashlib.new(algorithm, b'blob ' + str(os.fstat(f.fileno()).st_size).encode() + b'\0')
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    if h.hexdigest() != oid:
        raise RuntimeError('Recovered file failed object verification; destination not published.')


def recover(repo, ref, dest, forbidden=(), file=None):
    requested = Path(dest).expanduser()
    # Resolve the trusted parent, not the final entry (which may be a dangling link).
    dest = requested.parent.resolve() / requested.name
    if requested.name in ('', '..') or os.path.lexists(dest) or any(within(dest, p) for p in forbidden):
        raise RuntimeError('Recovery destination must be new and outside source/state.')
    commit = output(git(repo, 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}'))
    items = []
    # Validate every path before creating destination. Reject case-insensitive collisions.
    seen = {}
    for row in git(repo, 'ls-tree', '-r', '-z', '--full-tree', commit).stdout.split(b'\0'):
        if not row: continue
        meta, raw = row.split(b'\t', 1); mode, kind, oid = meta.split(b' ')
        parts = os.fsdecode(raw).split('/')
        if len(parts) < 2 or parts[0] != 'workspace' or any(p in ('', '.', '..') or p.casefold() == '.git' for p in parts):
            raise RuntimeError('Unsafe history path.')
        if kind != b'blob' or mode not in (b'100644', b'100755'): raise RuntimeError('Unsupported history object.')
        for i in range(2, len(parts) + 1):
            raw_prefix = '/'.join(parts[1:i])
            key = unicodedata.normalize('NFC', raw_prefix).casefold()
            if key in seen and seen[key] != raw_prefix: raise RuntimeError('Colliding recovery path.')
            seen[key] = raw_prefix
        items.append((Path(*parts[1:]), mode, oid.decode()))
    if file is not None:
        wanted = workspace_path(file)
        items = [item for item in items if item[0].as_posix() == wanted]
        if not items: raise RuntimeError('File is not present in selected snapshot.')
    if not items: raise RuntimeError('Empty recovery tree.')
    dest.parent.mkdir(parents=True, exist_ok=True)
    # A hard kill can leave a private staging folder, never an incomplete final folder.
    with tempfile.TemporaryDirectory(prefix='.pale-restore-', dir=dest.parent) as scratch:
        staged = Path(scratch) / 'contents'
        staged.mkdir(mode=0o700)
        for rel, mode, oid in items:
            path = staged / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as f:
                git(repo, 'cat-file', 'blob', oid, stdout=f)
            verify_staged_blob(path, oid)
            path.chmod(0o700 if mode == b'100755' else 0o600)
        publish_new_directory(staged, dest)
    print(f'Restored {len(items)} files to {dest}')


def workspace_path(value):
    parts = value.split('/')
    if any(part in ('', '.', '..') or part.casefold() == '.git' for part in parts) or '\\' in value:
        raise RuntimeError('Use a relative workspace file path without traversal.')
    return value


def diff(repo, older, newer, file=None):
    refs = [output(git(repo, 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}'))
            for ref in (older, newer)]
    args = ['--literal-pathspecs', 'diff', '--no-ext-diff', '--no-textconv', '--no-color', *refs, '--']
    if file is not None: args.append('workspace/' + workspace_path(file))
    data = git(repo, *args).stdout
    sys.stdout.buffer.write(data)


def agent_registered(state):
    return sys.platform == 'darwin' and run(['launchctl', 'print', 'gui/'+str(os.getuid())+'/'+label(state)],
                                             check=False).returncode == 0


def doctor(state, cfg, network=False):
    checks = []
    def add(name, ok, detail): checks.append({'check': name, 'ok': bool(ok), 'detail': detail})
    status = read_json(state / 'status.json', {})
    try:
        src = select_source(cfg['source'], state)
        add('source', str(src) == cfg['source'] and identity(src.stat()) == cfg['identity'] and os.access(src, os.R_OK | os.X_OK), 'Source path, identity and root access.')
    except (OSError, RuntimeError) as e: add('source', False, str(e))
    add('git', shutil.which('git') is not None, 'Git executable on PATH.')
    try:
        current = head(state / 'history.git')
        add('history', bool(current) and current == status.get('commit'), 'Main ref matches recorded snapshot.')
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        add('history', False, str(e))
    add('python', sys.version_info >= (3, 10), sys.version.split()[0])
    add('local freshness', status.get('local') == 'ok' and age_seconds(status.get('last_local_success')) <= STALE_SECONDS,
        'Last local success: ' + str(status.get('last_local_success')))
    if sys.platform == 'darwin':
        registered = agent_registered(state)
        add('agent registered', registered, 'Use schedule to enable or refresh.')
        add('agent freshness', registered and status.get('agent_version') == VERSION and age_seconds(status.get('last_agent_success')) <= STALE_SECONDS,
            'Last agent success: ' + str(status.get('last_agent_success')))
        startup = state / 'agent-startup.log'
        if startup.exists() and startup.stat().st_size:
            add('agent startup log', False, 'Inspect private agent-startup.log; after resolving errors archive it manually.')
        if plist_path(state).exists():
            try:
                payload_data = plistlib.loads(plist_path(state).read_bytes())
                interpreter, script = payload_data['ProgramArguments'][:2]
                add('agent executable', os.access(interpreter, os.X_OK) and Path(script).is_file(),
                    'Installed Python and script exist.')
                add('agent version', Path(script).is_file() and Path(script).read_bytes() == Path(__file__).read_bytes() and payload_data['ProgramArguments'][-1] == 'agent-run',
                    'Installed script matches current CLI; use schedule after upgrading.')
            except (OSError, ValueError, KeyError, IndexError, TypeError) as e: add('agent executable', False, str(e))
    if cfg.get('remote'):
        add('cloud freshness', status.get('cloud') == 'ok' and age_seconds(status.get('last_cloud_success')) <= STALE_SECONDS
            and status.get('cloud_commit') == status.get('commit'), 'Last upload: ' + str(status.get('last_cloud_success')))
        if network:
            try:
                info = remote_info(cfg['remote']['name'])
                add('remote identity', info['id'] == cfg['remote']['id'], 'Private repository identity checked.')
            except Exception as e: add('remote identity', False, str(e))
    print(json.dumps(checks, indent=2, ensure_ascii=False))
    return 0 if all(c['ok'] for c in checks) else 1


def label(state):
    return 'io.pale.snapshot.' + hashlib.sha256(os.fsencode(str(state))).hexdigest()[:16]


def plist_path(state):
    return Path.home() / 'Library/LaunchAgents' / (label(state) + '.plist')


def payload(state, interpreter, script):
    return {'Label': label(state), 'ProgramArguments': [str(interpreter), str(script), '--state', str(state), 'agent-run'],
            'RunAtLoad': True, 'StartCalendarInterval': [{'Minute': 0}, {'Minute': 30}],
            'EnvironmentVariables': {'PATH': SAFE_PATH, 'PALE_SNAPSHOT_AGENT': '1'},
            'StandardOutPath': os.devnull, 'StandardErrorPath': str(state / 'agent-startup.log'),
            'ProcessType': 'Background'}


def mac_only():
    if sys.platform != 'darwin': raise RuntimeError('LaunchAgent requires macOS.')


def pause(state):
    mac_only(); domain = 'gui/' + str(os.getuid()); p = plist_path(state)
    run(['launchctl', 'bootout', domain + '/' + label(state)], check=False)
    if run(['launchctl', 'print', domain + '/' + label(state)], check=False).returncode == 0:
        raise RuntimeError('Agent is still registered; pause failed.')
    if p.exists(): p.unlink()


def schedule(state):
    mac_only()
    with lock(state): read_json(state / 'config.json')
    pause(state)
    script = install_copy(state)
    p = plist_path(state); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(plistlib.dumps(payload(state, Path(sys.executable).absolute(), script))); p.chmod(0o600)
    run(['plutil', '-lint', p]); domain = 'gui/' + str(os.getuid())
    run(['launchctl', 'enable', domain + '/' + label(state)], check=False)
    run(['launchctl', 'bootstrap', domain, p]); run(['launchctl', 'print', domain + '/' + label(state)])
    print('Agent registered. Verify last_agent_success in status after execution.')


def install_copy(state):
    with lock(state):
        read_json(state / 'config.json')
        script = state / 'snapshot.py'
        if Path(__file__).resolve() != script.resolve():
            fd, tmp = tempfile.mkstemp(dir=state)
            try:
                with os.fdopen(fd, 'wb') as f: f.write(Path(__file__).read_bytes())
                os.replace(tmp, script)
            finally:
                if os.path.exists(tmp): os.unlink(tmp)
        return script


def agent_run(state):
    # Serialize log writes and capture together; keep only the most recent bounded bytes.
    with lock(state):
        stream = io.StringIO()
        try:
            with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                cfg = read_json(state / 'config.json')
                if cfg.get('schema') != 1: raise RuntimeError('Unsupported configuration schema.')
                code = snapshot(state, cfg)
        except Exception as e:
            stream.write('Error: ' + str(e) + '\n'); code = 1
        path = state / 'agent.log'
        prior = b''
        if path.exists():
            with path.open('rb') as f:
                f.seek(max(0, path.stat().st_size - MAX_LOG))
                prior = f.read(MAX_LOG)
        data = (prior + (now() + ' ' + stream.getvalue()).encode('utf-8', 'replace'))[-MAX_LOG:]
        fd, tmp = tempfile.mkstemp(dir=state)
        try:
            with os.fdopen(fd, 'wb') as f: f.write(data)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
        return code


def main(argv=None):
    if sys.version_info < (3, 10):
        raise RuntimeError('Python 3.10 or newer required.')
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--version', action='version', version=VERSION)
    p.add_argument('--state', default=str(DEFAULT), help='Dedicated private state directory')
    sub = p.add_subparsers(dest='command', required=True)
    q = sub.add_parser('init'); q.add_argument('source')
    q = sub.add_parser('snapshot'); q.add_argument('--message')
    q = sub.add_parser('history'); q.add_argument('--all', action='store_true')
    q = sub.add_parser('mark'); q.add_argument('name')
    q = sub.add_parser('rebind'); q.add_argument('source'); q.add_argument('--confirm', action='store_true')
    q = sub.add_parser('restore'); q.add_argument('ref', nargs='?', default='refs/heads/main'); q.add_argument('--to', required=True); q.add_argument('--file')
    q = sub.add_parser('diff'); q.add_argument('older'); q.add_argument('newer', nargs='?', default='refs/heads/main'); q.add_argument('--file')
    q = sub.add_parser('doctor'); q.add_argument('--network', action='store_true')
    q = sub.add_parser('remote-enable'); q.add_argument('repository'); q.add_argument('--confirm-upload', action='store_true')
    q = sub.add_parser('recover-repo'); q.add_argument('repository'); q.add_argument('ref', nargs='?', default='refs/heads/main'); q.add_argument('--to', required=True)
    q = sub.add_parser('recover-cloud'); q.add_argument('repository'); q.add_argument('ref', nargs='?', default='refs/heads/main'); q.add_argument('--to', required=True)
    for a in ('status', 'verify', 'remote-disable', 'schedule', 'pause', 'agent-run', 'install-copy'): sub.add_parser(a)
    a = p.parse_args(argv); state = state_path(a.state)
    if a.command == 'recover-repo': recover(Path(a.repository).expanduser().resolve(strict=True), a.ref, a.to, (Path(a.repository).expanduser().resolve(strict=True),)); return 0
    if a.command == 'recover-cloud':
        remote_info(a.repository)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'history.git'
            run(['git', '-c', 'credential.helper=', '-c', 'credential.helper=!gh auth git-credential', '-c', 'http.followRedirects=false', 'clone', '--bare', remote_url(a.repository), repo], env=git_env(), timeout=300)
            recover(repo, a.ref, a.to)
        return 0
    if a.command == 'agent-run': return agent_run(state)
    if a.command == 'install-copy': print(install_copy(state)); return 0
    if a.command == 'schedule': schedule(state); return 0
    if a.command == 'pause': pause(state); return 0
    if a.command == 'init':
        source = select_source(a.source, state)
    with lock(state):
        path = state / 'config.json'; repo = state / 'history.git'
        if a.command == 'init':
            if path.exists() or repo.exists(): raise RuntimeError('State already initialized; do not overwrite history.')
            cfg = {'schema': 1, 'source': str(source), 'identity': identity(source.stat()), 'remote': None}
            # Save config first; on initial failure the user can correct the source and retry snapshot.
            atom_json(path, cfg); return snapshot(state, cfg)
        cfg = read_json(path)
        if cfg.get('schema') != 1: raise RuntimeError('Unsupported configuration schema.')
        if a.command == 'snapshot': return snapshot(state, cfg, a.message)
        if a.command == 'doctor': return doctor(state, cfg, a.network)
        if a.command == 'diff': diff(repo, a.older, a.newer, a.file); return 0
        if a.command == 'status':
            status = read_json(state / 'status.json', {})
            status.update(source=cfg['source'], state=str(state), remote=cfg.get('remote'))
            if not cfg.get('remote'): status.update(cloud='disabled', cloud_error=None, cloud_failures=0)
            if sys.platform == 'darwin': status['agent_registered'] = agent_registered(state)
            print(json.dumps(status, ensure_ascii=False, indent=2)); return 0
        if a.command == 'rebind':
            if not a.confirm: raise RuntimeError('Confirm this is the same workspace with --confirm.')
            new = select_source(a.source, state); updated = dict(cfg, source=str(new), identity=identity(new.stat()))
            captured = capture(state, updated, 'Rebind source'); atom_json(path, updated); return snapshot(state, updated, captured=captured)
        if a.command == 'verify': git(repo, 'fsck', '--full', timeout=300); print('Git integrity verified. Test a restore separately.'); return 0
        if a.command == 'history':
            args = ['log', '--format=%h %ad %d %s', '--date=iso-strict']
            if not a.all: args += ['-n', '30']
            print(output(git(repo, *args))); return 0
        if a.command == 'restore': recover(repo, a.ref, a.to, (Path(cfg['source']), state), a.file); return 0
        if a.command == 'mark':
            git(repo, 'check-ref-format', 'refs/tags/' + a.name)
            if git(repo, 'show-ref', '--verify', '--quiet', 'refs/tags/' + a.name, check=False).returncode == 0:
                raise RuntimeError('Tag already exists; refusing overwrite.')
            return snapshot(state, cfg, tag=a.name)
        if a.command == 'remote-enable':
            if not a.confirm_upload: raise RuntimeError('Review source and complete history; pass --confirm-upload to authorize upload.')
            if cfg.get('remote'): raise RuntimeError('Remote already configured; disable it first.')
            info = remote_info(a.repository)
            if not info['isEmpty']: reconnect_check(state, cfg.get('previous_remote'), info)
            cfg['remote'] = {'name': info['nameWithOwner'], 'id': info['id']}; atom_json(path, cfg)
            status = read_json(state / 'status.json', {})
            for key in ('last_cloud_success', 'cloud_commit', 'cloud_notified'):
                status.pop(key, None)
            status.update(cloud='pending', cloud_error=None, cloud_failures=0)
            atom_json(state / 'status.json', status)
            return snapshot(state, cfg)
        if a.command == 'remote-disable':
            if cfg.get('remote'): cfg['previous_remote'] = cfg['remote']
            cfg['remote'] = None; atom_json(path, cfg)
            status = read_json(state / 'status.json', {})
            status.update(cloud='disabled', cloud_error=None, cloud_failures=0)
            atom_json(state / 'status.json', status)
            print('Uploads disabled; no remote data deleted.'); return 0
    return 0


if __name__ == '__main__':
    try: sys.exit(main())
    except (Exception, KeyboardInterrupt) as e:
        print('Error: ' + str(e), file=sys.stderr); sys.exit(1)
