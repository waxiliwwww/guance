"""Exercise real inbox SQLite, runtime HTTP and jobs; only harness/transport substituted."""
import json,sqlite3,sys,tempfile,threading,time,unittest,uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import channel_dispatch as dispatch
import runtime_client,agent_config,shared_history
from agent_runtime.store import RuntimeStore
from agent_runtime.service import RuntimeService,ProviderRegistry
from agent_runtime.server import make_server,load_token
from agent_runtime.contracts import RunResult


class ControlledHarness:
    """Native-history substitute. HTTP scheduling/storage are never mocked."""
    capabilities={'provider':'fake','resume':True,'interrupt':True}
    def __init__(self,seen,histories,gate):self.seen=seen;self.histories=histories;self.gate=gate
    def run(self,request,on_event,cancel_event):
        native=request.native_session_id or 'fake-'+uuid.uuid4().hex
        user=request.prompt.rsplit('用户消息：\n',1)[-1]
        history=self.histories.setdefault(native,[])
        self.seen.append(dict(native=native,prompt=request.prompt,user=user,prior=list(history),images=list(request.images)))
        on_event(dict(type='session',provider='fake',native_session_id=native))
        on_event(dict(type='progress',provider='fake',text='开始处理'))
        if user=='BLOCK':
            while not self.gate.wait(.01):
                if cancel_event.is_set():return RunResult(native,'','cancelled','用户已取消')
        if user=='LONG':reply='分段正文：'+''.join(str(i%10) for i in range(5200))
        else:reply='已处理 '+user+'；本会话之前：'+'|'.join(history)
        history.append(user)
        return RunResult(native,reply,'completed')


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.data=self.root/'data';self.data.mkdir()
        workspace=self.data/'workspace';workspace.mkdir()
        runtime=self.data/'agent-runtime';runtime.mkdir()
        (runtime/'settings.json').write_text(json.dumps(dict(provider='fake',model='fake-model',cwd=str(workspace))),encoding='utf8')
        self.store=RuntimeStore(runtime);self.seen=[];self.histories={};self.gate=threading.Event()
        registry=ProviderRegistry();registry.register('fake',lambda:ControlledHarness(self.seen,self.histories,self.gate))
        self.service=RuntimeService(self.store,registry,2)
        self.server=make_server(self.service,load_token(runtime),0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.service.start()
        self.patches=[patch.object(dispatch,'DATA',self.data),patch.object(runtime_client,'DATA',self.data),
            patch.object(runtime_client,'BASE','http://127.0.0.1:'+str(self.server.server_port)),
            patch.object(agent_config,'DATA',self.data),patch.object(shared_history,'DB',self.data/'conversation.sqlite')]
        for p in self.patches:p.start()
        self.inboxes={};self.deliveries=[];self.unknown=set();self.acks=[]
        for channel in ('weixin','qq'):
            db=sqlite3.connect(self.data/(channel+'.sqlite'),timeout=15);db.row_factory=sqlite3.Row
            db.execute('CREATE TABLE inbox(id TEXT PRIMARY KEY,body TEXT,status TEXT,received REAL,reply TEXT,client_id TEXT,error TEXT)')
            db.commit();dispatch.migrate(db);self.inboxes[channel]=db
    def tearDown(self):
        self.gate.set();self.service.close();self.server.shutdown();self.server.server_close();self.thread.join(2)
        for db in self.inboxes.values():db.close()
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()
    def add(self,channel,text,identity=None,age=0):
        identity=identity or uuid.uuid4().hex;db=self.inboxes[channel]
        db.execute('INSERT INTO inbox(id,body,status,received) VALUES (?,?,?,?)',(identity,json.dumps({'text':text}),'pending',time.time()-age));db.commit();return identity
    def row(self,channel,identity):return self.inboxes[channel].execute('SELECT * FROM inbox WHERE id=?',(identity,)).fetchone()
    def deliver(self,channel,row,reply,error):
        db=self.inboxes[channel];reply=dispatch.clip(reply,row,1800)
        # Production transports also persist before crossing the external boundary.
        db.execute("UPDATE inbox SET status='sending',reply=?,client_id=COALESCE(client_id,?),error=? WHERE id=?",(reply,'test-'+row['id'],error,row['id']));db.commit()
        self.deliveries.append(dict(channel=channel,id=row['id'],reply=reply,error=error))
        state='send_unknown' if (channel,row['id']) in self.unknown else 'sent'
        db.execute('UPDATE inbox SET status=? WHERE id=?',(state,row['id']));db.commit()
    def pump(self,ack=None):
        for channel,db in self.inboxes.items():
            dispatch.pump(db,channel,lambda m:m['text'],lambda row,reply,error,c=channel:self.deliver(c,row,reply,error),ack=ack)
    def until(self,condition,timeout=6):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            self.pump()
            if condition():return
            time.sleep(.015)
        self.fail('condition not reached; jobs='+str(self.store.jobs()))
    def sent(self,channel,identity):return self.row(channel,identity)['status']=='sent'
    def test_weixin_and_qq_resume_one_default_session_without_history_replay(self):
        shared_history.record('weixin','old','旧微信资料','旧答复')
        a=self.add('weixin','记住第一件事');self.until(lambda:self.sent('weixin',a))
        b=self.add('qq','接着聊第二件事');self.until(lambda:self.sent('qq',b))
        first=self.row('weixin',a);second=self.row('qq',b)
        one=self.store.job(first['agent_job_id']);two=self.store.job(second['agent_job_id'])
        self.assertEqual(one['session_id'],two['session_id'])
        self.assertEqual(self.store.session(one['session_id'])['key'],'owner-default')
        self.assertEqual(self.seen[0]['native'],self.seen[1]['native'])
        self.assertEqual(self.seen[1]['prior'],['记住第一件事'])
        self.assertIn('旧微信资料',self.seen[0]['prompt']);self.assertNotIn('旧微信资料',self.seen[1]['prompt'])

    def test_push_control_without_model(self):
        settings=dict(channels=['qq','weixin'],push_paused=False)
        def api(path,body=None):
            if body:settings.update(body)
            return settings
        with patch('mcp_tools.api',side_effect=api):
            for channel,text,paused in [('weixin','帮我关掉推送吧',True),('qq','恢复推送',False)]:
                identity=self.add(channel,text);self.pump()
                self.assertTrue(self.sent(channel,identity))
                self.assertEqual(settings['push_paused'],paused)
            self.assertIsNone(dispatch.push_intent('怎么关闭推送？'))
            self.assertFalse(self.store.jobs())

    def test_learning_uses_owner_raw_text_and_failure_does_not_block_reply(self):
        import evolution
        seen=[]
        original=evolution.ingest
        def capture(root,channel,identity,text):
            seen.append((channel,identity,text));return original(root,channel,identity,text)
        with patch.object(evolution,'ingest',capture):
            identity=self.add('weixin','别再发机械回执')
            self.until(lambda:self.sent('weixin',identity))
            self.assertEqual(seen,[('weixin',identity,'别再发机械回执')])
            self.assertTrue(evolution.status(self.data)['rules'])
            status=self.add('qq','学习记录');self.until(lambda:self.sent('qq',status))
            self.assertEqual(len(seen),1) # controls and generated replies are not feedback
            self.assertIn('当前生效',self.row('qq',status)['reply'])
            undo=self.add('qq','撤销上次学习');self.until(lambda:self.sent('qq',undo))
            self.assertEqual(evolution.status(self.data)['rules'],[])
            self.assertIn('已撤回',self.row('qq',undo)['reply'])
            off=self.add('weixin','停止自动学习');self.until(lambda:self.sent('weixin',off))
            self.assertFalse(evolution.status(self.data)['enabled'])
            on=self.add('qq','开启自动学习');self.until(lambda:self.sent('qq',on))
            self.assertTrue(evolution.status(self.data)['enabled'])
        with patch.object(evolution,'ingest',side_effect=OSError('isolated storage fault')):
            identity=self.add('qq','日常问题仍然能聊')
            self.until(lambda:self.sent('qq',identity))
            self.assertEqual(self.row('qq',identity)['learning_error'],'OSError')
            self.assertIn('日常问题仍然能聊',self.row('qq',identity)['reply'])
    def test_long_running_job_does_not_block_progress_stop_or_followup(self):
        slow=self.add('weixin','BLOCK');self.pump()
        self.until(lambda:self.row('weixin',slow)['status']=='agent_running')
        self.assertFalse(self.sent('weixin',slow))
        progress=self.add('qq','任务进度');self.pump()
        self.assertTrue(self.sent('qq',progress));self.assertIn('处理中',self.row('qq',progress)['reply'])
        stop=self.add('qq','停止当前任务');self.pump()
        self.assertTrue(self.sent('qq',stop));self.assertIn('已请求停止',self.row('qq',stop)['reply'])
        self.until(lambda:self.sent('weixin',slow))
        self.assertIn('已取消',self.row('weixin',slow)['reply'])
        follow=self.add('weixin','继续新的问题');self.until(lambda:self.sent('weixin',follow))
        self.assertIn('继续新的问题',self.row('weixin',follow)['reply'])
    def test_invalid_result_pages_do_not_poison_following_messages(self):
        base=self.add('weixin','先有一个结果');self.until(lambda:self.sent('weixin',base))
        job_id=self.row('weixin',base)['agent_job_id']
        invalids=[self.add('qq','/result '+job_id+' '+value) for value in ('oops','-1','1 extra')]
        missing=self.add('qq','/result does-not-exist 0');following=self.add('qq','后续仍能正常处理')
        self.until(lambda:self.sent('qq',following))
        for identity in invalids:
            self.assertTrue(self.sent('qq',identity));self.assertIn('用法',self.row('qq',identity)['reply'])
        self.assertTrue(self.sent('qq',missing));self.assertIn('未找到',self.row('qq',missing)['reply'])
        self.assertIn('后续仍能正常处理',self.row('qq',following)['reply'])
        self.assertEqual(len(self.seen),2) # controls never reach the harness
    def test_change_topic_is_conversation_not_a_new_session_command(self):
        first=self.add('weixin','先聊一件事');self.until(lambda:self.sent('weixin',first))
        topic=self.add('qq','换个话题');self.until(lambda:self.sent('qq',topic))
        self.assertEqual(dispatch.active_key(),'owner-default')
        self.assertEqual(self.seen[0]['native'],self.seen[1]['native'])
        self.assertEqual(self.seen[1]['user'],'换个话题')
        self.assertEqual(self.seen[1]['prior'],['先聊一件事'])
        self.assertEqual(len(self.store.sessions()),1)
    def test_new_session_does_not_import_old_chat_and_switches_both_channels(self):
        shared_history.record('weixin','old','绝不能自动灌进新会话的旧资料','旧答复')
        first=self.add('weixin','旧会话问题');self.until(lambda:self.sent('weixin',first))
        new=self.add('qq','新建会话');self.until(lambda:self.sent('qq',new))
        self.assertTrue(dispatch.active_key().startswith('chat-'))
        next_message=self.add('weixin','新会话问题');self.until(lambda:self.sent('weixin',next_message))
        self.assertNotEqual(self.seen[0]['native'],self.seen[1]['native'])
        self.assertEqual(self.seen[1]['prior'],[])
        self.assertNotIn('旧资料',self.seen[1]['prompt']);self.assertNotIn('旧会话问题',self.seen[1]['prompt'])
        self.assertEqual(self.row('weixin',next_message)['agent_session'],dispatch.active_key())
    def test_frozen_inbox_survives_lost_submission_receipt_without_reexecution(self):
        identity=self.add('weixin','BLOCK');self.pump()
        original=self.row('weixin',identity);job_id=original['agent_job_id']
        self.assertTrue(job_id);self.assertTrue(original['agent_prompt']);self.assertTrue(original['agent_session']);self.assertTrue(original['agent_config'])
        # Recreate a crash after server accepted submit but before inbox got its ID.
        db=self.inboxes['weixin'];db.execute("UPDATE inbox SET status='pending',agent_job_id=NULL WHERE id=?",(identity,));db.commit()
        self.gate.set()
        self.until(lambda:self.sent('weixin',identity))
        self.assertEqual(self.row('weixin',identity)['agent_job_id'],job_id)
        for _ in range(3):self.pump()
        self.assertEqual(len(self.store.jobs()),1);self.assertEqual(len(self.seen),1)
        self.assertEqual(len(self.deliveries),1)
    def test_ambiguous_final_send_and_restart_do_not_resend(self):
        identity=self.add('qq','只发一次');self.unknown.add(('qq',identity))
        self.until(lambda:self.row('qq',identity)['status']=='send_unknown')
        dispatch.migrate(self.inboxes['qq'])
        for _ in range(3):self.pump()
        self.assertEqual(self.row('qq',identity)['status'],'send_unknown')
        self.assertEqual(len(self.deliveries),1);self.assertEqual(len(self.seen),1)
    def test_clipped_reply_can_retrieve_full_persisted_output_by_pages(self):
        identity=self.add('qq','LONG');self.until(lambda:self.sent('qq',identity))
        row=self.row('qq',identity);job=self.store.job(row['agent_job_id'])
        self.assertLessEqual(len(row['reply']),1800);self.assertIn('/result '+job['id']+' 0',row['reply'])
        full=job['final_text'];self.assertGreater(len(full),5000)
        parts=[]
        for index in range((len(full)+1399)//1400):
            msg=self.add('weixin','/result '+job['id']+' '+str(index));self.pump();self.assertTrue(self.sent('weixin',msg))
            text=self.row('weixin',msg)['reply'];parts.append(text.rsplit('\n下一段：',1)[0].removesuffix('\n已到末尾。'))
        self.assertEqual(''.join(parts),full);self.assertEqual(len(self.seen),1)
    def public_progress(self,identity,text='已经核对了来源，正在比较两份结果。',phase='commentary',item_type='agentMessage',native_type='item/completed'):
        job_id=self.row('weixin',identity)['agent_job_id']
        self.store.append_event(job_id,dict(type='progress',native_type=native_type,
            data={'item':{'type':item_type,'phase':phase,'text':text}}))
    def test_correction_is_delivered_to_running_turn_without_second_job(self):
        corrections=[]
        def steer(adapter,prompt,images=None):
            corrections.append((prompt,images));return {'status':'accepted','accepted':True}
        with patch.object(ControlledHarness,'steer',steer,create=True):
            first=self.add('weixin','BLOCK');self.until(lambda:bool(self.seen))
            correction=self.add('weixin','改用新的条件');self.until(lambda:self.row('weixin',correction)['status']=='steered')
            self.assertEqual(len(self.store.jobs()),1);self.assertEqual(len(corrections),1)
            self.assertIn('改用新的条件',corrections[0][0]);self.assertIsNone(self.row('weixin',correction)['reply'])
            self.assertEqual(self.deliveries,[])
            self.assertTrue(any(x['text']=='改用新的条件' for x in shared_history.recent()))
            dispatch.migrate(self.inboxes['weixin']);self.pump();self.assertEqual(len(corrections),1)
            self.gate.set();self.until(lambda:self.sent('weixin',first))
            self.assertEqual([(d['channel'],d['id']) for d in self.deliveries],[('weixin',first)])

    def test_other_inbox_queues_its_own_question_and_old_mirror_is_retired(self):
        first=self.add('weixin','BLOCK');self.until(lambda:bool(self.seen))
        first_job=self.row('weixin',first)['agent_job_id']
        mirror='followup-result:'+first_job
        db=self.inboxes['qq']
        db.execute("INSERT INTO inbox(id,body,status,received,agent_job_id) VALUES (?,?,?,?,?)",
                   (mirror,json.dumps({'text':'旧补充'}),'agent_running',time.time(),first_job))
        db.commit();dispatch.migrate(db)
        question=self.add('qq','独立的新问题')
        self.until(lambda:self.row('qq',question)['status']=='agent_queued')
        self.assertEqual(self.row('qq',mirror)['status'],'cancelled')
        self.assertEqual(self.deliveries,[])
        self.gate.set();self.until(lambda:self.sent('weixin',first) and self.sent('qq',question))
        self.assertEqual({(d['channel'],d['id']) for d in self.deliveries},{('weixin',first),('qq',question)})
        self.assertEqual(len(self.deliveries),2)
        self.assertEqual(self.seen[1]['native'],self.seen[0]['native'])
        self.assertEqual(self.seen[1]['prior'],['BLOCK'])

    def test_dsh_goal_keeps_legacy_budget_and_returns_to_each_original_inbox(self):
        from agent_runtime.dsh import DshAdapter
        from agent_runtime.goal_budget import _schema, _used
        self.service.drain(True)
        calls=[];started=threading.Event()
        class Fixture:
            capabilities={'provider':'dsh'}
            def run(inner,request,on_event,cancel_event):
                plan=request.config['dsh_goal'];calls.append(plan);started.set()
                self.gate.wait(4)
                goal={**plan['identity'],'nativeGoalId':'goal-native','phase':'blocked','roundsStarted':2,
                      'blockedReason':{'code':'round-limit'}}
                on_event({'type':'goal','provider':'dsh','goal':{**goal,'status':'blocked'}})
                return DshAdapter.goal_outcome('session-existing',plan,{'goal':goal,'text':'已保留文件',
                    'reason':'completed','halt':None,'usage':{'turns':2,'elapsed_seconds':2,'usage_units':50}},[],cancel_event)
        self.service.registry.register('dsh',Fixture)
        session=self.store.create_session('owner-default','dsh','model',str(self.data/'workspace'))
        seed=self.store.submit(session['id'],'legacy goal');self.store.claim()
        self.store.append_event(seed['id'],{'type':'goal','goal':{'createdAt':17,'objective':'旧目标','status':'active'}})
        self.store.finish(seed['id'],'yielded','已有成果',usage={'run':{'turns':1,'elapsed_seconds':7,'usage_units':120}})
        with self.store.connect() as db:
            _schema(db)
            db.execute('INSERT INTO goal_allowances VALUES (?,?,?)',(session['id']+':17',
                json.dumps({'max_turns':3,'max_seconds':70,'max_usage_units':1000}),seed['id']))
        self.service.drain(False)
        first=self.add('weixin','/goal resume')
        self.pump();self.assertTrue(started.wait(4))
        self.pump();self.assertEqual(self.deliveries,[])
        self.gate.set();self.until(lambda:self.sent('weixin',first))
        self.assertIn('累计 3 轮、9 秒、170',self.row('weixin',first)['reply'])
        second=self.add('qq','/goal resume')
        self.until(lambda:self.sent('qq',second))
        self.assertIn('累计 3 轮、9 秒、170',self.row('qq',second)['reply'])
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0]['remaining']['max_turns'],2)
        self.assertEqual(calls[0]['identity']['createdAt'],17)
        self.assertEqual([d['channel'] for d in self.deliveries],['weixin','qq'])

    def test_goal_during_work_queues_in_same_session_without_steer_or_receipt(self):
        corrections=[]
        def steer(adapter,prompt,images=None):
            corrections.append(prompt);return {'status':'accepted','accepted':True}
        with patch.object(ControlledHarness,'steer',steer,create=True):
            first=self.add('weixin','BLOCK');self.until(lambda:bool(self.seen))
            goal=self.add('qq','/goal 完成下一项工作');self.pump()
            row=self.row('qq',goal);job=self.store.job(row['agent_job_id'])
            self.assertEqual(job['status'],'queued');self.assertEqual(corrections,[])
            self.assertEqual(job['session_id'],self.store.job(self.row('weixin',first)['agent_job_id'])['session_id'])
            self.assertEqual(self.deliveries,[]);self.assertIsNone(row['ack_status'])
            dispatch.migrate(self.inboxes['qq']);self.pump()
            self.assertEqual(len(self.store.jobs()),2)
            self.gate.set();self.until(lambda:self.sent('weixin',first) and self.sent('qq',goal))
            self.assertEqual([x['user'] for x in self.seen],['BLOCK','/goal 完成下一项工作'])
            self.assertEqual(self.seen[0]['native'],self.seen[1]['native'])
            self.assertEqual(sum(x['id']==goal for x in self.deliveries),1)

    def test_yielded_progress_exposes_limits_and_persisted_result_without_model(self):
        # Seed an already-ended task without racing the live worker for claim().
        # drain holds the same service lock as claim; controls still use real HTTP.
        self.service.drain(True)
        session=runtime_client.ensure_session('owner-default',dispatch.model_runtime.config(False))
        job=self.store.submit(session['id'],'limited work','budget-status');self.store.claim()
        self.store.finish(job['id'],'yielded','累计额度已到限，成果保留；追加需明确授权。',usage={'run':{'turns':3,'elapsed_seconds':95.2,'usage_units':1200}})
        progress=self.add('qq','任务进度');self.pump()
        reply=self.row('qq',progress)['reply']
        self.assertIn('本次已用 3 轮、95 秒、1200 用量单位',reply)
        self.assertIn('累计额度已到限',reply);self.assertIn('/result '+job['id']+' 0',reply)
        read=self.add('weixin','/result '+job['id']+' 0');self.pump()
        self.assertIn('累计额度已到限',self.row('weixin',read)['reply']);self.assertEqual(self.seen,[])

    def test_attachment_download_keeps_controls_live_and_passes_native_image(self):
        import attachments
        release=threading.Event();started=threading.Event();image=self.root/'test.png';image.write_bytes(b'fixture')
        def receive(channel,message):
            started.set();release.wait(3)
            return [{'status':'ready','kind':'image','path':str(image),'name':'test.png'}]
        with patch.object(attachments,'receive',receive):
            image_id=self.add('weixin','')
            db=self.inboxes['weixin'];db.execute('UPDATE inbox SET body=? WHERE id=?',(json.dumps({'text':'','item_list':[{'type':2}]}),image_id));db.commit()
            self.pump();self.assertTrue(started.wait(1));self.assertEqual(self.row('weixin',image_id)['status'],'attachment_loading')
            progress=self.add('weixin','任务进度');followup=self.add('weixin','请解释图片')
            self.pump();self.assertTrue(self.sent('weixin',progress));self.assertEqual(self.row('weixin',followup)['status'],'pending')
            release.set();self.until(lambda:self.sent('weixin',image_id) and self.sent('weixin',followup))
            self.assertEqual(self.seen[0]['images'],[str(image)])
            self.assertEqual(self.seen[1]['user'],'请解释图片')

    def test_attachment_and_earlier_text_keep_original_session_when_topic_changes(self):
        import attachments
        release=threading.Event();started=threading.Event();image=self.root/'old-topic.png';image.write_bytes(b'fixture')
        def receive(channel,message):
            started.set();release.wait(6)
            return [{'status':'ready','kind':'image','path':str(image),'name':'old-topic.png'}]
        with patch.object(attachments,'receive',receive):
            try:
                image_id=self.add('weixin','')
                db=self.inboxes['weixin']
                db.execute('UPDATE inbox SET body=? WHERE id=?',(json.dumps({'text':'','item_list':[{'type':2}]}),image_id));db.commit()
                old_text=self.add('weixin','旧话题的图片说明')
                self.pump();self.assertTrue(started.wait(1))
                self.assertEqual(self.row('weixin',image_id)['status'],'attachment_loading')
                self.assertEqual(self.row('weixin',old_text)['status'],'pending')
                # The other channel can switch the active conversation during download.
                changed=self.add('qq','新建会话');self.pump()
                self.assertTrue(self.sent('qq',changed));new_key=dispatch.active_key()
                self.assertTrue(new_key.startswith('chat-'))
                new_message=self.add('qq','新话题的问题')
                self.until(lambda:self.sent('qq',new_message))
                self.assertEqual(self.row('qq',new_message)['agent_session'],new_key)
                release.set()
                self.until(lambda:self.sent('weixin',image_id) and self.sent('weixin',old_text))
                for identity in (image_id,old_text):
                    row=self.row('weixin',identity)
                    self.assertEqual(row['agent_session'],'owner-default')
                    self.assertEqual(self.store.session(self.store.job(row['agent_job_id'])['session_id'])['key'],'owner-default')
                image_run=next(r for r in self.seen if r['images'])
                old_run=next(r for r in self.seen if r['user']=='旧话题的图片说明')
                new_run=next(r for r in self.seen if r['user']=='新话题的问题')
                self.assertEqual(image_run['native'],old_run['native'])
                self.assertNotEqual(image_run['native'],new_run['native'])
                self.assertEqual(new_run['prior'],[])
            finally:release.set()

    def test_stop_during_download_cancels_preparing_inputs_across_channels(self):
        import attachments
        # Use production inbox locations so a QQ stop must find WeChat's loader.
        for channel,folder in (('weixin','text-state'),('qq','qq-state')):
            path=self.data/folder/'messages.sqlite';path.parent.mkdir()
            old=self.inboxes[channel];db=sqlite3.connect(path,timeout=15);db.row_factory=sqlite3.Row
            old.backup(db);old.close();self.inboxes[channel]=db
        release=threading.Event();started=threading.Event();image=self.root/'cancelled.png';image.write_bytes(b'fixture')
        futures=[];submit=dispatch.DOWNLOADS.submit
        def tracked_submit(*args,**kwargs):
            future=submit(*args,**kwargs);futures.append(future);return future
        def receive(channel,message):
            started.set();release.wait(6)
            return [{'status':'ready','kind':'image','path':str(image),'name':'cancelled.png'}]
        with patch.object(attachments,'receive',receive),patch.object(dispatch.DOWNLOADS,'submit',tracked_submit):
            try:
                image_id=self.add('weixin','')
                db=self.inboxes['weixin']
                db.execute('UPDATE inbox SET body=? WHERE id=?',(json.dumps({'text':'','item_list':[{'type':2}]}),image_id));db.commit()
                queued_text=self.add('weixin','停止之前的排队文字')
                self.pump();self.assertTrue(started.wait(1))
                self.assertEqual(self.row('weixin',image_id)['status'],'attachment_loading')
                self.assertEqual(self.row('weixin',queued_text)['status'],'pending')
                self.assertEqual(self.store.jobs(),[])
                stop=self.add('qq','停止');self.pump()
                self.assertTrue(self.sent('qq',stop));self.assertIn('还没开始处理的消息也停下了',self.row('qq',stop)['reply'])
                for identity in (image_id,queued_text):
                    self.assertEqual(self.row('weixin',identity)['status'],'cancelled')
                    self.assertIsNone(self.row('weixin',identity)['agent_job_id'])
                # Let the actual loader finish: its guarded UPDATE must not revive input.
                release.set()
                for future in futures:future.result(timeout=3)
                for _ in range(3):self.pump()
                self.assertEqual(self.store.jobs(),[]);self.assertEqual(self.seen,[])
                self.assertFalse(any(d['id'] in (image_id,queued_text) for d in self.deliveries))
                later=self.add('weixin','停止之后的新请求');self.until(lambda:self.sent('weixin',later))
                self.assertEqual([r['user'] for r in self.seen],['停止之后的新请求'])
                self.assertEqual(self.seen[0]['images'],[])
                self.assertEqual(self.seen[0]['prior'],[])
            finally:
                release.set()
                for future in futures:future.result(timeout=3)

    def test_running_and_queued_without_public_commentary_send_no_template(self):
        first=self.add('weixin','BLOCK',age=60)
        self.until(lambda:self.row('weixin',first)['status']=='agent_running')
        second=self.add('qq','等前一条完成',age=30)
        def ack(row,text):self.acks.append(text)
        for _ in range(4):self.pump(ack=ack)
        self.assertEqual(self.acks,[])
        self.assertIsNone(self.row('weixin',first)['ack_status'])
        self.assertIsNone(self.row('qq',second)['ack_status'])
        self.gate.set();self.until(lambda:self.sent('weixin',first) and self.sent('qq',second))
        self.assertEqual(self.acks,[])

    def test_model_process_messages_never_reach_chat_even_after_restart(self):
        identity=self.add('weixin','BLOCK')
        self.until(lambda:self.row('weixin',identity)['status']=='agent_running')
        def ack(row,text):self.acks.append(text)
        # Neither analysis, unclassified agent messages, deltas nor tools are public progress.
        for text,phase,kind,native in [('私有分析','analysis','agentMessage','item/completed'),
                                     ('内部推理','commentary','reasoning','item/completed'),
                                     ('无phase不能外发',None,'agentMessage','item/completed'),
                                     ('工具输出','commentary','commandExecution','item/completed'),
                                     ('尚未完成的片段','commentary','agentMessage','item/started')]:
            self.public_progress(identity,text,phase,kind,native)
        self.store.append_event(self.row('weixin',identity)['agent_job_id'],dict(type='progress',native_type='item/completed',data={'item':{'type':'agentMessage','text':'缺少phase，也不能外发。'}}))
        self.pump(ack=ack);self.assertEqual(self.acks,[])
        self.public_progress(identity,'   ')
        self.public_progress(identity,'已查到两处差异，正在核对它们的时间。')
        self.public_progress(identity,'第二条公开进展也不重复转发。')
        for _ in range(4):self.pump(ack=ack)
        self.assertEqual(self.acks,[])
        dispatch.migrate(self.inboxes['weixin']);self.pump(ack=ack)
        self.assertEqual(len(self.acks),0)

    def test_completed_reply_is_delivered_without_late_commentary(self):
        identity=self.add('weixin','BLOCK')
        self.until(lambda:self.row('weixin',identity)['status']=='agent_running')
        self.public_progress(identity)
        self.gate.set();deadline=time.monotonic()+3
        while self.store.job(self.row('weixin',identity)['agent_job_id'])['status']!='completed' and time.monotonic()<deadline:time.sleep(.01)
        self.pump(ack=lambda row,text:self.acks.append(text))
        self.assertTrue(self.sent('weixin',identity));self.assertEqual(self.acks,[])
        self.assertEqual(len(self.deliveries),1)

    def test_slow_attachment_does_not_send_routine_receipt(self):
        import attachments
        release=threading.Event();started=threading.Event();futures=[];submit=dispatch.DOWNLOADS.submit
        def tracked_submit(*args,**kwargs):
            future=submit(*args,**kwargs);futures.append(future);return future
        def receive(channel,message):
            started.set();release.wait(6);return []
        with patch.object(attachments,'receive',receive),patch.object(dispatch.DOWNLOADS,'submit',tracked_submit):
            try:
                identity=self.add('weixin','',age=10);db=self.inboxes['weixin']
                db.execute('UPDATE inbox SET body=? WHERE id=?',(json.dumps({'text':'','item_list':[{'type':2}]}),identity));db.commit()
                ack=lambda row,text:self.acks.append(text)
                self.pump(ack=ack);self.assertTrue(started.wait(1));self.assertEqual(self.acks,[])
                db.execute('UPDATE inbox SET received=? WHERE id=?',(time.time()-25,identity));db.commit()
                for _ in range(3):self.pump(ack=ack)
                self.assertEqual(self.acks,[])
                self.assertIsNone(self.row('weixin',identity)['ack_status'])
            finally:
                release.set()
                for future in futures:future.result(timeout=3)

if __name__=='__main__':unittest.main()
