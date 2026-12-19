import importlib.util
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'snapshot.py'
spec = importlib.util.spec_from_file_location('snapshot', SCRIPT)
s = importlib.util.module_from_spec(spec); spec.loader.exec_module(s)

class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name).resolve()
        self.source = self.root/'example notes'; self.source.mkdir(); self.state = self.root/'state'; self.repo = self.state/'history.git'
        self.put('笔记/第一章.md', b'hello\r\n'); self.put('assets/image.bin', b'\x00\xff\x01')
        self.put('.gitattributes', b'*.md text eol=lf\n*.bin filter=lfs\n'); self.put('.gitignore', b'*.md\n')
        self.put('.obsidian/config.json', b'private config'); self.put('.git/config', b'private Git'); self.put('.DS_Store', b'ignore')
        self.cli('init', self.source)
    def tearDown(self): self.tmp.cleanup()
    def put(self, name, data):
        p = self.source/name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(data)
    def cli(self, *args, ok=True, env=None):
        p = subprocess.run([sys.executable, str(SCRIPT), '--state', str(self.state), *map(str,args)], capture_output=True, text=True, env=env)
        if ok: self.assertEqual(p.returncode, 0, p.stdout+p.stderr)
        else: self.assertNotEqual(p.returncode, 0, p.stdout+p.stderr)
        return p
    def head(self): return s.head(self.repo)
    def test_bytes_exclusions_and_attributes(self):
        dest = self.root/'restore'; self.cli('restore','--to',dest)
        self.assertEqual((dest/'笔记/第一章.md').read_bytes(), b'hello\r\n')
        self.assertEqual((dest/'assets/image.bin').read_bytes(), b'\x00\xff\x01')
        self.assertTrue((dest/'.gitattributes').is_file()); self.assertTrue((dest/'.gitignore').is_file())
        for excluded in ['.obsidian','.git','.DS_Store']: self.assertFalse((dest/excluded).exists())
        self.assertTrue((self.source/'.obsidian/config.json').exists())
    def test_no_change(self):
        old=self.head(); self.cli('snapshot'); self.assertEqual(self.head(),old)
    def test_edit_delete_history(self):
        old=self.head(); self.put('笔记/第一章.md',b'edited'); (self.source/'assets/image.bin').unlink(); self.cli('snapshot')
        self.assertNotEqual(self.head(),old); dest=self.root/'old'; self.cli('restore',old,'--to',dest)
        self.assertEqual((dest/'笔记/第一章.md').read_bytes(),b'hello\r\n'); self.assertTrue((dest/'assets/image.bin').exists())
        dest=self.root/'new'; self.cli('restore','--to',dest); self.assertFalse((dest/'assets/image.bin').exists())
    def test_no_overwrite(self):
        self.cli('restore','--to',self.source,ok=False); self.cli('restore','--to',self.source/'new',ok=False)
        self.assertFalse((self.source/'new').exists()); self.assertEqual((self.source/'笔记/第一章.md').read_bytes(),b'hello\r\n')
    def test_restore_refuses_occupied_names(self):
        absent = self.root/'missing-target'
        for kind in ('file', 'directory', 'dangling'):
            dest = self.root/kind
            if kind == 'file': dest.write_bytes(b'untouched')
            elif kind == 'directory': dest.mkdir()
            else: dest.symlink_to(absent)
            before = dest.lstat()
            self.cli('restore', '--to', dest, ok=False)
            self.assertEqual(dest.lstat().st_ino, before.st_ino)
            if kind == 'file': self.assertEqual(dest.read_bytes(), b'untouched')
            elif kind == 'directory': self.assertEqual(list(dest.iterdir()), [])
            else: self.assertEqual(dest.readlink(), absent)
        self.assertFalse(absent.exists())

    def test_publish_never_replaces_late_arrival(self):
        publish = s.publish_new_directory
        for kind in ('file', 'empty-dir', 'dangling'):
            dest = self.root/('late-' + kind)
            def arrive(staged, requested):
                self.assertFalse(os.path.lexists(requested))
                self.assertTrue((staged/'assets/image.bin').is_file())
                if kind == 'file': requested.write_bytes(b'another process')
                elif kind == 'empty-dir': requested.mkdir()
                else: requested.symlink_to(self.root/'nowhere')
                occupied = requested.lstat().st_ino
                try: publish(staged, requested)
                finally: self.assertEqual(requested.lstat().st_ino, occupied)
            with patch.object(s, 'publish_new_directory', arrive), self.assertRaises(OSError):
                s.recover(self.repo, 'HEAD', dest)
            if kind == 'file': self.assertEqual(dest.read_bytes(), b'another process')
            elif kind == 'empty-dir': self.assertEqual(list(dest.iterdir()), [])
            else: self.assertTrue(dest.is_symlink()); self.assertFalse((self.root/'nowhere').exists())
            self.assertEqual(list(self.root.glob('.pale-restore-*')), [])

    def test_staging_failure_and_corrupt_output(self):
        recorded_git = s.git
        for kind in ('io-error', 'wrong-bytes'):
            dest = self.root/kind; seen = []
            def write(repo, *args, **kwargs):
                if args[:2] == ('cat-file', 'blob'):
                    seen.append(args[-1]); self.assertFalse(os.path.lexists(dest))
                    if len(seen) == 2:
                        kwargs['stdout'].write(b'incomplete')
                        if kind == 'io-error': raise OSError('synthetic write interruption')
                        return subprocess.CompletedProcess([], 0)
                return recorded_git(repo, *args, **kwargs)
            with patch.object(s, 'git', write), self.assertRaises((RuntimeError, OSError)):
                s.recover(self.repo, 'HEAD', dest)
            self.assertEqual(len(seen), 2)
            self.assertFalse(os.path.lexists(dest))
            self.assertEqual(list(self.root.glob('.pale-restore-*')), [])
        healthy = self.root/'retry-new'
        self.cli('restore', '--to', healthy)
        self.assertEqual((healthy/'assets/image.bin').read_bytes(), b'\x00\xff\x01')
        self.assertEqual((healthy/'笔记/第一章.md').read_bytes(), b'hello\r\n')

    def test_unsupported_publish_has_no_fallback(self):
        dest = self.root/'unsupported'
        with patch.object(s.sys, 'platform', 'unknown'), self.assertRaisesRegex(RuntimeError, 'unavailable'):
            s.recover(self.repo, 'HEAD', dest)
        self.assertFalse(os.path.lexists(dest))
        self.assertEqual(list(self.root.glob('.pale-restore-*')), [])

    def test_killed_restore_exposes_no_partial_final(self):
        # Block after the first real, verified staged blob, not after an arbitrary delay.
        import select
        child = """import runpy,sys
from pathlib import Path
g=runpy.run_path(sys.argv[1]); recover=g['recover']; verify=g['verify_staged_blob']
def gate(p,oid):
    verify(p,oid); print('staged',flush=True); sys.stdin.buffer.read(1)
recover.__globals__['verify_staged_blob']=gate
recover(Path(sys.argv[2]), 'HEAD', Path(sys.argv[3]))
"""
        dest = self.root/'visible-only-when-complete'
        with subprocess.Popen([sys.executable, '-IB', '-c', child, str(SCRIPT), str(self.repo), str(dest)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                self.assertTrue(select.select([proc.stdout], [], [], 10)[0])
                self.assertEqual(proc.stdout.readline(), b'staged\n')
                self.assertFalse(os.path.lexists(dest))
            finally:
                proc.kill(); proc.wait(timeout=5)
        self.assertFalse(os.path.lexists(dest))
        leftover = list(self.root.glob('.pale-restore-*'))
        self.assertEqual(len(leftover), 1)
        self.assertEqual(leftover[0].stat().st_mode & 0o777, 0o700)
        self.cli('restore', '--to', dest)
        expected = {'.gitattributes', '.gitignore', '笔记/第一章.md', 'assets/image.bin'}
        self.assertEqual({p.relative_to(dest).as_posix() for p in dest.rglob('*') if p.is_file()}, expected)
        for path in expected: self.assertEqual((dest/path).read_bytes(), (self.source/path).read_bytes())

    def test_symlink(self):
        old=self.head(); (self.source/'linked.md').symlink_to('/tmp/nonexistent'); self.cli('snapshot',ok=False); self.assertEqual(self.head(),old)
    def test_empty(self):
        old=self.head(); (self.source/'笔记/第一章.md').unlink(); self.cli('snapshot',ok=False); self.assertEqual(self.head(),old)
    def test_placeholder(self):
        old=self.head(); self.put('.waiting.md.icloud',b'x'); self.cli('snapshot',ok=False); self.assertEqual(self.head(),old)
    def test_replacement(self):
        old=self.head(); self.source.rename(self.root/'old'); self.source.mkdir(); self.put('new.md',b'x'); self.cli('snapshot',ok=False); self.assertEqual(self.head(),old)
    def test_case_collision(self):
        old=self.head(); self.put('A/n.md',b'a'); self.put('a/m.md',b'b')
        if (self.source/'A').samefile(self.source/'a'): self.skipTest('case-insensitive volume')
        self.cli('snapshot',ok=False); self.assertEqual(self.head(),old)
    def test_tag_and_verify(self):
        self.cli('mark','first-draft'); self.assertIn('first-draft',self.cli('history').stdout); self.cli('mark','first-draft',ok=False); self.cli('verify')
    def test_cloud_error_does_not_lose_local(self):
        cfg=s.read_json(self.state/'config.json'); cfg['remote']={'name':'example/private','id':'example'}; self.put('new.md',b'x'); old=self.head()
        with patch.object(s,'push',side_effect=RuntimeError('offline')): self.assertEqual(s.snapshot(self.state,cfg),2)
        self.assertNotEqual(self.head(),old); self.assertEqual(s.read_json(self.state/'status.json')['local'],'ok')
    def test_reject_public(self):
        fake=subprocess.CompletedProcess([],0,b'{"visibility":"PUBLIC","isPrivate":false,"nameWithOwner":"example/data","id":"A"}',b'')
        with patch.object(s,'gh',return_value=fake):
            with self.assertRaises(RuntimeError): s.remote_info('example/data')
    def test_reject_changed_remote_id(self):
        cfg={'remote':{'name':'example/data','id':'A'}}
        with patch.object(s,'remote_info',return_value={'id':'B'}), patch.object(s,'git') as g:
            with self.assertRaises(RuntimeError): s.push(self.state,cfg)
            g.assert_not_called()
    def test_gh_history_limit(self):
        cfg={'remote':{'name':'example/data','id':'A'}}
        with patch.object(s,'remote_info',return_value={'id':'A'}), patch.object(s,'git') as g:
            g.side_effect=[subprocess.CompletedProcess([],0,b'123\n',b''),subprocess.CompletedProcess([],0,b'blob 104857601\n',b'')]
            with self.assertRaises(RuntimeError): s.push(self.state,cfg)
            self.assertEqual(g.call_count,2)
    def test_env_isolation(self):
        self.put('new.md',b'new'); old=self.head(); self.cli('snapshot',env=dict(os.environ,GIT_DIR='/bad',GIT_WORK_TREE='/bad',GIT_INDEX_FILE='/bad')); self.assertNotEqual(self.head(),old)
    def test_concurrent(self):
        self.put('new.md',b'x'); args=[sys.executable,str(SCRIPT),'--state',str(self.state),'snapshot']
        p=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE); q=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        p.communicate(); q.communicate(); self.assertEqual(p.returncode,0); self.assertEqual(q.returncode,0); self.assertEqual(s.output(s.git(self.repo,'rev-list','--count','HEAD')),'2')
    def test_plist(self):
        d=s.payload(self.state,Path('/usr/bin/python3'),Path('/some path/snapshot.py')); self.assertEqual(plistlib.loads(plistlib.dumps(d)),d)
        self.assertEqual(d['StartCalendarInterval'],[{'Minute':0},{'Minute':30}]); self.assertNotEqual(s.label(self.state),s.label(self.root/'another'))
    def test_independent_remote_recovery(self):
        remote=self.root/'remote.git'; s.init_repo(remote); s.git(self.repo,'push',str(remote),'refs/heads/main:refs/heads/main'); dest=self.root/'remote-recovery'
        self.cli('recover-repo',remote,'--to',dest); self.assertEqual((dest/'笔记/第一章.md').read_bytes(),b'hello\r\n')
    def test_state_inside_source_refused_before_creation(self):
        bad=self.source/'state'; p=subprocess.run([sys.executable,str(SCRIPT),'--state',str(bad),'init',str(self.source)],capture_output=True); self.assertNotEqual(p.returncode,0); self.assertFalse(bad.exists())
    def test_rebind(self):
        new=self.root/'moved'; self.source.rename(new); self.cli('rebind',new,'--confirm'); self.assertEqual(s.read_json(self.state/'config.json')['source'],str(new)); self.cli('verify')
    def test_single_file_restore(self):
        dest=self.root/'one'; self.cli('restore','--file','笔记/第一章.md','--to',dest)
        self.assertEqual((dest/'笔记/第一章.md').read_bytes(),b'hello\r\n')
        self.assertFalse((dest/'assets').exists())
        for path in ('../outside','/absolute','missing.md'):
            dest=self.root/'bad'; self.cli('restore','--file',path,'--to',dest,ok=False)
            self.assertFalse(dest.exists())

    def test_diff_literal_path(self):
        old=self.head(); self.put('笔记/第一章.md',b'edited\n'); self.put('new.md',b'unrelated\n')
        self.cli('snapshot'); result=self.cli('diff',old,'--file','笔记/第一章.md')
        self.assertIn('+edited',result.stdout); self.assertNotIn('unrelated',result.stdout)

    def test_doctor_freshness(self):
        result=self.cli('doctor',ok=(sys.platform!='darwin'))
        checks={x['check']:x['ok'] for x in json.loads(result.stdout)}
        self.assertTrue(checks['local freshness'])
        status=s.read_json(self.state/'status.json'); status['last_local_success']='2000-01-01T00:00:00+00:00'
        s.atom_json(self.state/'status.json',status)
        checks={x['check']:x['ok'] for x in json.loads(self.cli('doctor',ok=False).stdout)}
        self.assertFalse(checks['local freshness'])

    def test_agent_log_bound(self):
        (self.state/'agent.log').write_bytes(b'x'*(s.MAX_LOG+100))
        self.cli('agent-run',env=dict(os.environ,PALE_SNAPSHOT_AGENT='1'))
        self.assertLessEqual((self.state/'agent.log').stat().st_size,s.MAX_LOG)
        self.assertIn('last_agent_success',s.read_json(self.state/'status.json'))

    def test_notification_threshold(self):
        status={}
        with patch.object(s.sys,'platform','darwin'), patch.dict(os.environ,{'PALE_SNAPSHOT_AGENT':'1'}), patch.object(s,'run') as notify:
            notify.return_value=subprocess.CompletedProcess([],0,b'',b'')
            s.notify(status,'local'); s.notify(status,'local'); notify.assert_not_called()
            s.notify(status,'local'); s.notify(status,'local')
            self.assertEqual(notify.call_count,1)

    def test_remote_disable_status(self):
        cfg=s.read_json(self.state/'config.json'); cfg['remote']={'name':'example/data','id':'A'}
        s.atom_json(self.state/'config.json',cfg)
        status=s.read_json(self.state/'status.json'); status.update(cloud='ok',cloud_error=None)
        s.atom_json(self.state/'status.json',status)
        self.cli('remote-disable')
        cfg=s.read_json(self.state/'config.json')
        self.assertEqual(cfg['previous_remote']['id'],'A')
        self.assertIsNone(cfg['remote'])
        self.assertEqual(s.read_json(self.state/'status.json')['cloud'],'disabled')

    def test_reconnect_requires_same_ancestor(self):
        info={'nameWithOwner':'example/data','id':'A'}
        previous={'name':'example/data','id':'A'}
        with self.assertRaises(RuntimeError): s.reconnect_check(self.state,None,info)
        with self.assertRaises(RuntimeError): s.reconnect_check(self.state,{'id':'B'},info)
        sha=self.head()
        with patch.object(s,'git') as g:
            g.side_effect=[subprocess.CompletedProcess([],0,(sha+'\trefs/heads/main\n').encode(),b''),subprocess.CompletedProcess([],0,b'',b'')]
            s.reconnect_check(self.state,previous,info)
            self.assertEqual(g.call_count,2)
        with patch.object(s,'git') as g:
            g.side_effect=[subprocess.CompletedProcess([],0,(sha+'\trefs/heads/main\n').encode(),b''),subprocess.CompletedProcess([],1,b'',b'')]
            with self.assertRaises(RuntimeError): s.reconnect_check(self.state,previous,info)

    def test_mark_single_capture(self):
        cfg=s.read_json(self.state/'config.json')
        with patch.object(s,'capture',wraps=s.capture) as c:
            self.assertEqual(s.snapshot(self.state,cfg,tag='one-capture'),0)
            self.assertEqual(c.call_count,1)

    def test_agent_records_version(self):
        self.cli('agent-run',env=dict(os.environ,PALE_SNAPSHOT_AGENT='1'))
        self.assertEqual(s.read_json(self.state/'status.json')['agent_version'],s.VERSION)

    def test_install_copy_preserves_history(self):
        old=self.head()
        self.cli('install-copy')
        self.assertEqual((self.state/'snapshot.py').read_bytes(),SCRIPT.read_bytes())
        self.assertEqual(self.head(),old)

    def test_recover_repo_refuses_inside_repository(self):
        self.cli('recover-repo',self.repo,'--to',self.repo/'restore',ok=False)
        self.assertFalse((self.repo/'restore').exists())

    def test_rebind_single_capture(self):
        new=self.root/'moved'; self.source.rename(new)
        with patch.object(s,'capture',wraps=s.capture) as c:
            self.assertEqual(s.main(['--state',str(self.state),'rebind',str(new),'--confirm']),0)
            self.assertEqual(c.call_count,1)

    def test_missing_history_refuses_reinitialization(self):
        self.repo.rename(self.root/'saved.git')
        self.cli('snapshot',ok=False)
        self.assertFalse(self.repo.exists())
        self.assertEqual(s.read_json(self.state/'status.json')['local'],'error')

    def test_history_rewind_refused(self):
        old=self.head(); self.put('new.md',b'new'); self.cli('snapshot'); latest=self.head()
        s.git(self.repo,'update-ref','refs/heads/main',old,latest)
        self.cli('snapshot',ok=False)
        self.assertEqual(self.head(),old)

    def test_agent_failure_preserves_history(self):
        old=self.head()
        (self.source/'bad.md').symlink_to('/tmp/nonexistent')
        self.cli('agent-run',ok=False,env=dict(os.environ,PALE_SNAPSHOT_AGENT='1'))
        status=s.read_json(self.state/'status.json')
        self.assertEqual(status['local'],'error')
        self.assertEqual(status['local_failures'],1)
        self.assertEqual(self.head(),old)
        self.assertIn('Error:',(self.state/'agent.log').read_text())
        (self.source/'bad.md').unlink()
        self.cli('agent-run',env=dict(os.environ,PALE_SNAPSHOT_AGENT='1'))
        self.assertEqual(s.read_json(self.state/'status.json')['local_failures'],0)

    def test_installed_launcher_uses_selected_profile(self):
        self.cli('install-copy')
        launcher=SCRIPT.parent/'scripts/pale-snapshot'
        result=subprocess.run(['bash',str(launcher),'--state',str(self.state),'status'],
                              capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)['source'],str(self.source))
        self.assertEqual(json.loads(result.stdout)['commit'],self.head())

    def test_second_init_refuses(self):
        old=self.head(); self.cli('init',self.source,ok=False); self.assertEqual(self.head(),old)

if __name__ == '__main__': unittest.main()
