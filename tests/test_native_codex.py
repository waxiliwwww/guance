"""Native JSONL fixtures captured from 0.173.0-alpha.4.1; real child I/O/cancel."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
import subprocess
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'assistant'))
from agent_runtime.codex import CodexAdapter
from agent_runtime.contracts import RunRequest

NATIVE_ID = '01a2652e-371e-7d90-8dc8-0dcc65a76579'
SCRIPT = r'''
import json,subprocess,sys,time,os
def emit(value):print(json.dumps(value),flush=True)
scenario=sys.argv[1]
if scenario=='marker':
 from pathlib import Path
 Path(sys.argv[2]).write_text('executed')
if scenario=='error':
 print('Error: thread/resume failed: no rollout found',file=sys.stderr,flush=True)
 sys.exit(1)
emit({'type':'thread.started','thread_id':'01a2652e-371e-7d90-8dc8-0dcc65a76579'})
emit({'type':'turn.started'})
if scenario=='hang':
 child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)'])
 emit({'type':'item.started','item':{'id':'item_0','type':'command_execution','child_pid':child.pid,'native_pid':os.getpid()}})
 time.sleep(120)
emit({'type':'item.completed','item':{'id':'item_0','type':'agent_message','text':'native final'}})
if scenario!='incomplete':
 emit({'type':'turn.completed','usage':{'input_tokens':12,'output_tokens':2}})
'''

def alive(pid):
    if os.name == 'nt':
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x00100000, False, pid)
        if not handle:
            return False
        try:
            return ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 258
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False

class NativeCodexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = Path(self.tmp.name)
        self.script = self.cwd / 'native_fixture.py'
        self.script.write_text(SCRIPT, encoding='utf8')
        self.adapter = CodexAdapter('codex-fixture')
        self.events = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_fixture(self, scenario, request=None, callback=None):
        request = request or RunRequest('question', self.cwd, 'test-model')
        with patch.object(self.adapter, 'command', return_value=[sys.executable, str(self.script), scenario]):
            return self.adapter.run(request, callback or self.events.append, threading.Event())

    def test_native_id_progress_final_and_usage_are_delivered(self):
        result = self.run_fixture('complete')
        self.assertEqual(result.status, 'completed')
        self.assertEqual(result.native_session_id, NATIVE_ID)
        self.assertEqual(result.final_text, 'native final')
        self.assertEqual(result.usage['input_tokens'], 12)
        self.assertEqual(self.events[0]['type'], 'session')
        self.assertEqual(self.events[0]['provider'], 'codex')
        self.assertTrue(any(e['type'] == 'progress' for e in self.events))

    def test_missing_completion_is_failure_even_with_zero_exit_and_text(self):
        result = self.run_fixture('incomplete')
        self.assertEqual(result.status, 'failed')
        self.assertEqual(result.final_text, 'native final')

    def test_unknown_session_diagnostic_never_becomes_new_success(self):
        result = self.run_fixture('error', RunRequest('question', self.cwd, 'test', NATIVE_ID))
        self.assertEqual(result.status, 'failed')
        self.assertEqual(result.native_session_id, NATIVE_ID)
        self.assertIn('no rollout found', result.error)
        self.assertFalse(any(e['type'] == 'session' for e in self.events))

    def test_mismatched_resume_id_is_stopped(self):
        result = self.run_fixture('complete', RunRequest('question', self.cwd, 'test', '00000000-0000-4000-8000-000000000001'))
        self.assertEqual(result.status, 'failed')
        self.assertIn('different session', result.error)

    def test_cancellation_kills_native_process_tree_without_timeout(self):
        cancel = threading.Event()
        child_pids = []
        def callback(event):
            self.events.append(event)
            pid = event.get('data', {}).get('item', {}).get('child_pid')
            if pid:
                child_pids.append(pid)
                cancel.set()
        started = time.monotonic()
        with patch.object(self.adapter, 'command', return_value=[sys.executable, str(self.script), 'hang']):
            result = self.adapter.run(RunRequest('question', self.cwd, 'test'), callback, cancel)
        self.assertEqual(result.status, 'cancelled')
        self.assertLess(time.monotonic() - started, 10)
        self.assertTrue(child_pids)
        self.assertFalse(alive(child_pids[0]))

    def test_portable_configuration_and_explicit_resume(self):
        request = RunRequest('not in process command', self.cwd, 'test-model', NATIVE_ID, {
            'tool_servers': {'guance': {'command': 'python', 'args': ['tools.py'],
                'allowed_tools': ['get_quote'], 'approval': 'preauthorized'}},
            'web_search': True})
        args = self.adapter.command(request)
        self.assertEqual(args[-3:], ['resume', NATIVE_ID, '-'])
        self.assertNotIn('--last', args)
        self.assertNotIn('--ephemeral', args)
        self.assertNotIn(request.prompt, args)
        config = self.adapter.native_config(request.config)
        self.assertEqual(config['mcp_servers.guance.enabled_tools'], ['get_quote'])
        self.assertEqual(config['mcp_servers.guance.default_tools_approval_mode'], 'approve')
        self.assertEqual(config['web_search'], 'live')

    def test_cancel_before_start_never_invokes_cli(self):
        cancel = threading.Event(); cancel.set()
        with patch('subprocess.Popen') as popen:
            result = self.adapter.run(RunRequest('question', self.cwd, 'test'), self.events.append, cancel)
        self.assertEqual(result.status, 'cancelled')
        popen.assert_not_called()

    @unittest.skipUnless(os.name == 'nt', 'Windows owner-death Job Object contract')
    def test_hard_owner_exit_kills_native_and_grandchild(self):
        owner_script = self.cwd / 'owner.py'
        record = self.cwd / 'pids.json'
        module_path = str(Path(__file__).resolve().parents[1] / 'assistant')
        owner_script.write_text('''
import json,os,sys,threading
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,sys.argv[1])
from agent_runtime.codex import CodexAdapter
from agent_runtime.contracts import RunRequest
def callback(event):
 item=event.get('data',{}).get('item',{})
 if item.get('child_pid'):
  Path(sys.argv[3]).write_text(json.dumps(dict(owner_pid=os.getpid(),native_pid=item['native_pid'],grandchild_pid=item['child_pid'],native_session_id=event['native_session_id'])))
  os._exit(23)  # No adapter finally, native cancellation or graceful shutdown.
adapter=CodexAdapter('fixture')
with patch.object(adapter,'command',return_value=[sys.executable,sys.argv[2],'hang']):
 adapter.run(RunRequest('question',Path(sys.argv[2]).parent,'test'),callback,threading.Event())
''', encoding='utf8')
        owner = subprocess.Popen([sys.executable, str(owner_script), module_path,
                                  str(self.script), str(record)],
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            self.assertEqual(owner.wait(timeout=15), 23)
            pids = json.loads(record.read_text())
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and (alive(pids['native_pid']) or alive(pids['grandchild_pid'])):
                time.sleep(.05)
            self.assertFalse(alive(pids['native_pid']))
            self.assertFalse(alive(pids['grandchild_pid']))
            self.assertEqual(pids['native_session_id'], NATIVE_ID)
        finally:
            if owner.poll() is None:
                owner.kill(); owner.wait(timeout=5)

    @unittest.skipUnless(os.name == 'nt', 'Suspended native child assignment failure')
    def test_job_assignment_failure_prevents_child_execution(self):
        marker = self.cwd / 'unexpected_execution.txt'
        with patch.object(self.adapter, 'command', return_value=[sys.executable, str(self.script), 'marker', str(marker)]), \
                patch('agent_runtime.codex.WindowsJob.assign_and_resume', side_effect=PermissionError('job assignment denied')):
            result = self.adapter.run(RunRequest('question', self.cwd, 'test'), self.events.append, threading.Event())
        self.assertEqual(result.status, 'failed')
        self.assertIn('job assignment denied', result.error)
        self.assertFalse(marker.exists())
        self.assertFalse(any(e['type'] == 'session' for e in self.events))

if __name__ == '__main__':
    unittest.main()
