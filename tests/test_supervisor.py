"""Controlled real-process recovery; never starts production services or models."""
import json,os,shutil,socket,sqlite3,subprocess,sys,tempfile,time,unittest
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from supervisor import Supervisor,ServiceSpec,windows_inventory,same_command,save

REPO=Path(__file__).resolve().parents[1]
def free_port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]

class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.fixture=self.root/'controlled_service.py'
        self.fixture.write_text('import socket,sys,time\ns=socket.socket();s.bind(("127.0.0.1",int(sys.argv[1])));s.listen(1)\nwhile True:time.sleep(.1)\n')
        self.supervisors=[]
    def tearDown(self):
        for supervisor in self.supervisors:supervisor.close(stop_owned=True)
        self.tmp.cleanup()
    def spec(self,port,script=None):
        script=script or self.fixture
        return ServiceSpec('controlled',port,(sys.executable,'-X','utf8',str(script),str(port)),str(script))
    def supervisor(self,spec,**kw):
        s=Supervisor([spec],self.root/'supervisor',repo=self.root,**kw);self.supervisors.append(s);return s
    @unittest.skipUnless(os.name=='nt','Windows process inventory integration')
    def test_real_terminated_process_is_restarted_without_model_calls(self):
        port=free_port();s=self.supervisor(self.spec(port),base_backoff=.1,max_backoff=.2,stable_seconds=1)
        s.step();first=s.children['controlled'];time.sleep(.15);s.step()
        self.assertEqual(s.records['controlled']['phase'],'running')
        first.terminate();first.wait(timeout=5);s.step()
        self.assertEqual(s.records['controlled']['phase'],'backoff')
        time.sleep(.15);s.step();second=s.children['controlled'];time.sleep(.15);s.step()
        self.assertNotEqual(first.pid,second.pid);self.assertEqual(s.records['controlled']['phase'],'running')
        status=json.loads((self.root/'supervisor/status.json').read_text(encoding='utf8'))
        self.assertFalse(status['automatic_job_replay']);self.assertEqual(status['services']['controlled']['restarts'],2)
        self.assertEqual(second.args[3],str(self.fixture)) # fixture only, no harness/model
        save(REPO/'data/supervisor-verification/recovery.json',dict(test='real_controlled_process_restart',passed=True,
            first_pid=first.pid,recovered_pid=second.pid,port=port,restarts=2,model_calls=0,production_services_started=False,
            source_root=str(REPO),verified_at=time.time()))
    @unittest.skipUnless(os.name=='nt','Windows foreign process inventory integration')
    def test_foreign_port_is_not_adopted_or_terminated(self):
        port=free_port();foreign=self.root/'foreign.py';foreign.write_text(self.fixture.read_text())
        child=subprocess.Popen([sys.executable,str(foreign),str(port)],creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            time.sleep(.2);s=self.supervisor(self.spec(port));s.step()
            self.assertEqual(s.records['controlled']['phase'],'blocked');self.assertFalse(s.children)
            self.assertIsNone(child.poll())
        finally:child.terminate();child.wait(timeout=5)
    def test_command_identity_rejects_a_different_script_merely_mentioning_source(self):
        spec=self.spec(1)
        self.assertTrue(same_command({'command_line':'"'+sys.executable+'" -X utf8 "'+str(self.fixture)+'" 1'},spec))
        self.assertFalse(same_command({'command_line':'"'+sys.executable+'" "'+str(self.root/'other.py')+'" "'+str(self.fixture)+'"'},spec))
    def test_repeated_real_crashes_backoff_and_enter_bounded_cooldown(self):
        crash=self.root/'crash.py';crash.write_text('raise SystemExit(4)\n');clock=[100.]
        empty=lambda ports,pids:dict(listeners={},processes={})
        s=self.supervisor(self.spec(free_port(),crash),inventory=empty,clock=lambda:clock[0],base_backoff=1,max_backoff=4,burst_limit=2,burst_window=10,cooldown=30)
        s.step();s.children['controlled'].wait(timeout=5);clock[0]=101;s.step()
        self.assertEqual(s.records['controlled']['next_retry'],102)
        clock[0]=102;s.step();s.children['controlled'].wait(timeout=5);clock[0]=103;s.step()
        self.assertEqual(s.records['controlled']['phase'],'cooldown');self.assertEqual(s.records['controlled']['next_retry'],133)
        for tick in (104,110,120,132):clock[0]=tick;s.step()
        self.assertEqual(s.records['controlled']['restarts'],2)
    def test_sleep_gap_only_rechecks_sources_and_does_not_replay_durable_tasks(self):
        clock=[100.];spec=self.spec(12345)
        inventory=lambda ports,pids:dict(listeners={12345:99999},processes={99999:dict(command_line='"'+sys.executable+'" "'+str(self.fixture)+'" 12345')})
        s=self.supervisor(spec,inventory=inventory,clock=lambda:clock[0])
        database=self.root/'existing-runtime.sqlite'
        with closing(sqlite3.connect(database)) as db:
            with db:db.execute('CREATE TABLE jobs(id,status,prompt)');db.execute('INSERT INTO jobs VALUES (?,?,?)',('saved','completed','must not replay'))
        before=database.read_bytes();s.step();clock[0]=1000;s.step()
        self.assertEqual(s.resume_count,1);self.assertFalse(s.children);self.assertEqual(database.read_bytes(),before)
        self.assertIn('"job_replay": false',(self.root/'supervisor/events.log').read_text(encoding='utf8'))
    def test_pause_intent_prevents_launch(self):
        s=self.supervisor(self.spec(free_port()),inventory=lambda ports,pids:dict(listeners={},processes={}))
        save(self.root/'supervisor/intent.json',{'paused':True});s.step()
        self.assertFalse(s.children);self.assertTrue(json.loads((self.root/'supervisor/status.json').read_text())['paused'])
    @unittest.skipUnless(os.name=='nt','Windows current-user shortcut integration in isolated directory')
    def test_login_install_and_remove_in_isolated_startup_directory(self):
        startup=self.root/'isolated-startup';shell=shutil.which('pwsh')
        if not shell:self.skipTest('Existing authorized pwsh host unavailable; no policy override attempted')
        script=REPO/'install-login-startup.ps1'
        def call(*args):return subprocess.run([str(shell),'-NoProfile','-NonInteractive','-File',str(script),'-StartupDirectory',str(startup),'-Python',sys.executable,*args],capture_output=True,text=True,timeout=20)
        result=call();self.assertEqual(result.returncode,0,result.stderr)
        link=startup/'Guance Assistant.lnk';self.assertTrue(link.is_file())
        quoted="'"+str(link).replace("'","''")+"'"
        command='$s=(New-Object -ComObject WScript.Shell).CreateShortcut('+quoted+');@{target=$s.TargetPath;arguments=$s.Arguments;cwd=$s.WorkingDirectory}|ConvertTo-Json -Compress'
        inspect=subprocess.run([str(shell),'-NoProfile','-NonInteractive','-Command',command],capture_output=True,text=True,timeout=10)
        self.assertEqual(inspect.returncode,0,inspect.stderr);value=json.loads(inspect.stdout)
        self.assertIn(str(REPO/'assistant/supervisor.py'),value['arguments']);self.assertNotIn('ExecutionPolicy',value['arguments']);self.assertEqual(Path(value['target']).name,'pythonw.exe');self.assertEqual(Path(value['cwd']),REPO)
        result=call('-Remove');self.assertEqual(result.returncode,0,result.stderr);self.assertFalse(link.exists())
        result=call('-Preview');self.assertEqual(result.returncode,0,result.stderr);self.assertFalse(link.exists())

if __name__=='__main__':unittest.main()
