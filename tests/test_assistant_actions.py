import sys,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import notifications,model_runtime,monitor_worker
class ActionsTests(unittest.TestCase):
 def test_unknown_send_never_auto_repeated(self):
  with tempfile.TemporaryDirectory() as t,patch.object(notifications,'DB',Path(t)/'delivery.sqlite'),patch.object(notifications,'send_qq',side_effect=TimeoutError) as send:
   a=notifications.deliver('id','消息',('qq',));b=notifications.deliver('id','消息',('qq',))
   self.assertEqual(a[0]['status'],'send_unknown');self.assertTrue(b[0]['reused']);send.assert_called_once()
 def test_success_stored_once_and_channels_independent(self):
  with tempfile.TemporaryDirectory() as t,patch.object(notifications,'DB',Path(t)/'delivery.sqlite'),patch.object(notifications,'send_qq',return_value={}) as qq,patch.object(notifications,'send_weixin',side_effect=ValueError('context_expired')),patch.object(notifications.shared_history,'record'):
   a=notifications.deliver('id','消息');notifications.deliver('id','消息')
   self.assertEqual([r['status'] for r in a],['rejected','sent']);qq.assert_called_once()
 def test_crossing_notice_reuses_saved_facts_for_both_channels(self):
  from etfmonitor.movements import explain_observation
  saved={'kind':'观察条件','unique_key':'movement-crossing:2026-12-14:515880:retreat',
         'body':'冲高回落 · 通信ETF国泰 515880\n1.70% 达到 1.5% 观察阈值。记录价 0.405，报价 11:00:04。\n继续跟踪同一条件。'}
  event=explain_observation(saved)
  self.assertIn('为什么看：较日内高点回落 1.70%',event['body'])
  self.assertIn('接下来等：看后续有效报价的回落幅度是收窄还是继续扩大。',event['body'])
  self.assertIn('停止跟踪：较日内高点的回落幅度低于 1.5%',event['body'])
  receipt=[{'channel':channel,'status':'sent'} for channel in ('weixin','qq')]
  with patch.object(monitor_worker,'allowed',return_value=True),patch.object(monitor_worker.notifications,'deliver',return_value=receipt) as send:
   result=monitor_worker.immediate({'id':'prior-crossing'},event)
  self.assertEqual(set(result),{'weixin','qq'})
  send.assert_called_once_with('prior-crossing-event','主人，盘中有条观察信号。\n'+event['body'])
 def test_readonly_automatic_tool_set_does_not_activate_strategies(self):
  tools=model_runtime.config(True)['tool_servers']['guance']['allowed_tools']
  self.assertNotIn('save_tracking_plan',tools);self.assertNotIn('activate_strategy',tools)
 def test_reclaimed_monitor_job_reads_old_runtime_result_without_new_turn(self):
  client=model_runtime.runtime_client
  result={'id':'old','idempotency_key':'monitor:source','status':'completed','output':'{"analysis":"stored"}'}
  with patch.object(client,'sessions',return_value=[{'key':'guance-monitor','id':'s'}]),patch.object(client,'jobs',return_value=[result]),patch.object(client,'wait',return_value=result),patch.object(client,'submit') as submit:
   self.assertEqual(json.loads(model_runtime.run('same work',read_only=True,request_id='monitor:source'))['analysis'],'stored')
   submit.assert_not_called()
 def test_monitor_push_sends_brief_but_reuses_existing_delivery_body(self):
  job={'id':'saved','kind':'observation'}
  result={'analysis':'半导体短线转弱。'+'详细依据。'*100,
          'actions':['留意是否收回早盘低点。后续细节略。','完整风险条件。'],
          'sources':['数据源的原始字段']}
  with patch.object(monitor_worker,'allowed',return_value=True),patch.object(monitor_worker,'api'),patch.object(monitor_worker,'status'),patch.object(notifications,'saved_text',side_effect=[None,'已发过的原文']),patch.object(notifications,'deliver',return_value=[]) as send:
   monitor_worker.deliver_analysis(job,result)
   self.assertEqual(send.call_args.args,('saved-analysis','【观策研判】\n半导体短线转弱。\n留意是否收回早盘低点。\n详见观策看板。'))
   monitor_worker.deliver_analysis(job,result)
   send.assert_called_with('saved-analysis','已发过的原文')
  self.assertEqual(result['sources'],['数据源的原始字段'])
 def test_model_result_saved_before_delivery(self):
  calls=[]
  job={'id':'one','lease':'lease','kind':'test'}
  with patch.object(monitor_worker,'status'),patch.object(monitor_worker,'analyse',return_value={'analysis':'测试','notify':True,'sources':[],'actions':[]}),patch.object(monitor_worker,'api',side_effect=lambda path,body:calls.append(path)),patch.object(monitor_worker.notifications,'saved_text',return_value=None),patch.object(monitor_worker.notifications,'deliver',return_value=[{'channel':'qq','status':'sent'}]) as send:
   monitor_worker.process(job)
  self.assertEqual(calls,['/api/assistant/monitor/complete','/api/assistant/monitor/delivery']);send.assert_called_once()
if __name__=='__main__':unittest.main()
