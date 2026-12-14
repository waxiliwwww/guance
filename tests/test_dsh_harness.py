import json
from pathlib import Path
import sys
import tempfile
import unittest
from threading import Event
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'assistant'))
from agent_runtime.dsh import DshAdapter
from agent_runtime.contracts import RunRequest

class DshContract(unittest.TestCase):
    def test_maps_live_context_and_filtered_tools(self):
        with tempfile.TemporaryDirectory() as root:
            base=Path(root)/'base.md';base.write_text('CURRENT_BASE',encoding='utf8')
            request=RunRequest('user',root,'gpt-6.1-sol',config={
                'instructions':'CURRENT_CONTEXT','provider_options':{'model_instructions_file':str(base)},
                'tool_servers':{'personal':{'command':sys.executable,'args':['server.py','--session-id','logical'],
                    'allowed_tools':['get_conversation_history']}}})
            patches=DshAdapter().overlay(request)
            prompt=next(p for p in patches if p.get('id')=='system-prompt')
            self.assertIn('CURRENT_BASE',prompt['config']['personaPrefix'])
            self.assertIn('CURRENT_CONTEXT',prompt['config']['personaPrefix'])
            server=patches[-1]['insert'][0]['config']
            self.assertIn('logical',server['args'])
            self.assertIn('get_conversation_history',' '.join(server['args']))
            self.assertEqual(server['serverName'],'personal')
    def test_rejects_foreign_native_id(self):
        with tempfile.TemporaryDirectory() as root:
            result=DshAdapter().run(RunRequest('x',root,'gpt-6.1-sol','codex-id'),lambda e:None,Event())
            self.assertEqual(result.status,'failed')
            self.assertIn('DSH session ID',result.error)
    def test_no_silent_image_or_context_downgrade(self):
        for values in ({'context_only':True},{'images':('private.png',)}):
            with tempfile.TemporaryDirectory() as root:
                result=DshAdapter().run(RunRequest('x',root,'gpt-6.1-sol',**values),lambda e:None,Event())
                self.assertEqual(result.status,'failed')

if __name__=='__main__':unittest.main()
