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
    def test_channel_turn_model(self):
        config={'tool_servers':{key:{'command':sys.executable} for key in ('personal','guance')}}
        def route(text,channel='qq',**extra):
            prompt=f'当前回复渠道：{channel}。只在此渠道答复\n用户消息：\n{text}'
            req=RunRequest(prompt,Path.cwd(),'gpt-6.3-astra',config={**config,**extra})
            return DshAdapter().overlay(req)[0]['config']['model']
        self.assertEqual(route('还没提醒吗？'),'gpt-6-luna')
        self.assertEqual(route('159516现价','weixin'),'gpt-6-luna')
        self.assertEqual(route('你好',dsh_goal={'key':'test'}),'gpt-6.3-astra')
        for text in ('模拟买入是让我买吗？','159516现价，能买吗','你好\n继续研究','港药大跌','/goal 你好'):
            self.assertEqual(route(text),'gpt-6.3-astra')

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
    def test_chat_history_only_on_resumed_personal_chat(self):
        native='session-00000000-0000-0000-0000-000000000001'
        servers={key:dict(command=sys.executable) for key in ('guance','personal')}
        def enabled(**options):
            request=RunRequest('chat',Path.cwd(),'gpt-6.3-astra',native,config=options)
            return any(item['id']=='guance-chat-history' for patch in DshAdapter().overlay(request) for item in patch.get('insert',[]))
        self.assertTrue(enabled(tool_servers=servers))
        self.assertFalse(enabled(tool_servers=servers,dsh_goal={'active':True}))
        self.assertFalse(enabled(tool_servers={'guance':servers['guance']}))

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

    def test_reconstructs_legacy_usage_and_excludes_already_completed_readback(self):
        from agent_runtime.store import RuntimeStore
        from agent_runtime.goal_budget import _goal_key, _schema, _used
        with tempfile.TemporaryDirectory() as folder:
            store=RuntimeStore(Path(folder)/'runtime')
            session=store.create_session('old','codex','model',folder)
            goal={'createdAt':100,'objective':'historical','status':'active'}
            first=store.submit(session['id'],'historical request')
            store.claim()
            store.append_event(first['id'],{'type':'goal','goal':goal})
            for turn,number in [('first',100),('second',200)]:
                store.append_event(first['id'],{'type':'progress','native_type':'turn/started','turn_id':turn})
                store.append_event(first['id'],{'type':'progress','native_type':'turn/started'})
                counts={'inputTokens':number,'cachedInputTokens':number//2,'outputTokens':10}
                store.append_event(first['id'],{'type':'usage','data':{'turnId':turn},
                    'usage':{'total':counts,'last':{'inputTokens':100,'cachedInputTokens':50,'outputTokens':10}}})
            store.finish(first['id'],'completed','delivery')
            readback=store.submit(session['id'],'hello');store.claim()
            store.append_event(readback['id'],{'type':'goal','goal':{**goal,'status':'complete'}})
            store.finish(readback['id'],'completed','hi')
            failed=store.submit(session['id'],'/goal resume');store.claim()
            store.finish(failed['id'],'failed',error='ValueError: Native Codex executable not found')
            with store.connect() as db:
                _schema(db)
                key=_goal_key(session['id'],goal)
                db.execute('INSERT INTO goal_job_bindings VALUES (?,?)',(failed['id'],key))
                spent,unknown=_used(db,session['id'],key)
            self.assertEqual((spent['turns'],spent['usage_units'],unknown),(2,110,False))

if __name__=='__main__':unittest.main()
