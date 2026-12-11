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

    def test_diff_missing_file_is_not_an_unchanged_file(self):
        ref = self.head()
        self.assertEqual(self.cli('diff', ref, '--file', '笔记/第一章.md').stdout, '')
        result = self.cli('diff', ref, '--file', '笔记/第十一章.md', ok=False)
        self.assertIn('absent from both snapshots', result.stderr)
        self.assertEqual(result.stdout, '')

    def test_diff_directory_never_prints_its_descendants(self):
        old = self.head()
        self.put('笔记/第二章.md', b'A different chapter.\n')
        self.cli('snapshot')
        result = self.cli('diff', old, '--file', '笔记', ok=False)
        self.assertIn('directory', result.stderr)
        self.assertEqual(result.stdout, '')

    def test_diff_file_replaced_by_directory_never_expands_scope(self):
        self.put('Draft.md', b'A draft.\n')
        self.cli('snapshot'); old = self.head()
        (self.source / 'Draft.md').unlink()
        self.put('Draft.md/Unrelated.md', b'Another document.\n')
        self.cli('snapshot')
        new = self.head()
        for start, end, line in ((old, new, '-A draft.'), (new, old, '+A draft.')):
            result = self.cli('diff', start, end, '--file', 'Draft.md').stdout
            self.assertIn(line, result)
            self.assertNotIn('Unrelated.md', result)
            self.assertNotIn('Another document.', result)

    def test_diff_single_file_added_or_removed(self):
        old = self.head()
        self.put('Notes [A].md', b'New paragraph.\n')
        self.cli('snapshot'); new = self.head()
        self.assertIn('+New paragraph.', self.cli('diff', old, new, '--file', 'Notes [A].md').stdout)
        self.assertIn('-New paragraph.', self.cli('diff', new, old, '--file', 'Notes [A].md').stdout)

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
