import sys,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import notifications,model_runtime,monitor_worker
class ActionsTests(unittest.TestCase):
 def test_opt_in_digest_only_once(self):
  message=dict(id='brief-1',type='morning',text='盘前日报')
  prefs=dict(policy=dict(push_types=['morning']),channels=['qq'],automatic=False)
  def api(path):return prefs if path=='/api/settings' else dict(bulletins=[message])
  with tempfile.TemporaryDirectory() as t,patch.object(notifications,'DB',Path(t)/'delivery.sqlite'),patch.object(notifications,'send_qq') as qq,patch.object(notifications,'send_weixin') as wx,patch.object(notifications.shared_history,'record'),patch.object(monitor_worker,'api',side_effect=api),patch.object(monitor_worker,'status'):
   monitor_worker.recover_deliveries();monitor_worker.recover_deliveries()
   wx.assert_not_called();qq.assert_called_once_with('brief-1','盘前日报')

 def test_unknown_send_never_auto_repeated(self):
  with tempfile.TemporaryDirectory() as t,patch.object(notifications,'DB',Path(t)/'delivery.sqlite'),patch.object(notifications,'send_qq',side_effect=TimeoutError) as send:
   a=notifications.deliver('id','消息',('qq',));b=notifications.deliver('id','消息',('qq',))
   self.assertEqual(a[0]['status'],'send_unknown');self.assertTrue(b[0]['reused']);send.assert_called_once()
 def test_monitor_choices_do_not_override_chat(self):
  with tempfile.TemporaryDirectory() as t,patch.object(notifications,'DB',Path(t)/'delivery.sqlite'),patch.object(notifications,'send_qq') as qq,patch.object(notifications,'send_weixin') as wx,patch.object(notifications.shared_history,'record'),patch('mcp_tools.api',return_value={'channels':['qq']}) as settings:
   notifications.deliver('one','a')
   wx.assert_not_called();qq.assert_called_once()
   settings.return_value={'channels':[]}
   self.assertTrue(all(r['status']=='disabled' for r in notifications.deliver('two','b')))
   notifications.deliver('three','c',('weixin',),history_channel='weixin')
   wx.assert_called_once();qq.assert_called_once()
 @patch('mcp_tools.api',return_value={'channels':['weixin','qq']})
 def test_success_stored_once_and_channels_independent(self,settings):
  with tempfile.TemporaryDirectory() as t,patch.object(notifications,'DB',Path(t)/'delivery.sqlite'),patch.object(notifications,'send_qq',return_value={}) as qq,patch.object(notifications,'send_weixin',side_effect=ValueError('context_expired')),patch.object(notifications.shared_history,'record'):
   a=notifications.deliver('id','消息');notifications.deliver('id','消息')
   self.assertEqual([r['status'] for r in a],['rejected','sent']);qq.assert_called_once()
 def test_readonly_automatic_tool_set_does_not_activate_strategies(self):
  tools=model_runtime.config(True)['tool_servers']['guance']['allowed_tools']
  self.assertNotIn('save_tracking_plan',tools);self.assertNotIn('activate_strategy',tools)
 def test_reclaimed_monitor_job_reads_old_runtime_result_without_new_turn(self):
  client=model_runtime.runtime_client
  result={'id':'old','idempotency_key':'monitor:source','status':'completed','output':'{"analysis":"stored"}'}
  with patch.object(client,'sessions',return_value=[{'key':'guance-monitor','id':'s'}]),patch.object(client,'jobs',return_value=[result]),patch.object(client,'wait',return_value=result),patch.object(client,'submit') as submit:
   self.assertEqual(json.loads(model_runtime.run('same work',read_only=True,request_id='monitor:source'))['analysis'],'stored')
   submit.assert_not_called()
 def test_background_market_output_and_old_pending_results_stay_local(self):
  value={'analysis':'买入123份，模型自称已通过','notify':True,'sources':['fixture'],'actions':['买入']}
  job={'id':'old','lease':'lease','kind':'event','status':'complete','expires':4e9,'result':value}
  with patch.object(monitor_worker,'status'),patch.object(monitor_worker,'analyse',return_value=value),patch.object(monitor_worker,'api',return_value={'jobs':[job]}),patch.object(notifications,'deliver') as send:
   monitor_worker.process(job)
   monitor_worker.recover_deliveries()
   monitor_worker.deliver_analysis(job,value)
   send.assert_not_called()
 def test_model_result_saved_before_delivery(self):
  calls=[]
  job={'id':'one','lease':'lease','kind':'test'}
  with patch.object(monitor_worker,'status'),patch.object(monitor_worker,'analyse',return_value={'analysis':'测试','notify':True,'sources':[],'actions':[]}),patch.object(monitor_worker,'api',side_effect=lambda path,body:calls.append(path)),patch.object(monitor_worker.notifications,'saved_text',return_value=None),patch.object(monitor_worker.notifications,'deliver',return_value=[{'channel':'qq','status':'sent'}]) as send:
   monitor_worker.process(job)
  self.assertEqual(calls,['/api/assistant/monitor/complete','/api/assistant/monitor/delivery']);send.assert_called_once()
if __name__=='__main__':unittest.main()
