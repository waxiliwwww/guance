import unittest,tempfile,time,copy
from datetime import timedelta
from etfmonitor.storage import Store
from etfmonitor.service import Monitor
from etfmonitor.market import now_cn
from etfmonitor.workbench import matches,conditions_valid

class Market:
 def quote(self,code):
  n=now_cn();return dict(code=code,name='测试ETF',kind='etf',price=1.03,previous=1.,open=1.,high=1.04,low=1.,amount=2e8,turnover_pct=2.,date=n.date().isoformat(),timestamp=n.isoformat(),volume=100,source='受控报价')
class Notifier:
 def configured(self):return False
 def send(self,*a):raise AssertionError('不得发送真实通知')

class WorkbenchTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.m=Monitor(Store(self.tmp.name),Market(),Notifier());self.w=self.m.workbench
  self.w.universe.quotes=lambda codes:({c:self.m.market.quote(c) for c in codes},{})
 def tearDown(self):
  self.m.stop.set()
  for t in list(self.w.jobs.values()):t.join(2)
  self.tmp.cleanup()
 def draft(self,**kw):
  return self.w.plan(dict(title='跟踪方案',thesis='测试策略',scope='codes',codes=['159516'],conditions=[dict(field='change_pct',op='>=',value=2)],expires=now_cn().date().isoformat(),**kw))
 def wait(self):
  for _ in range(100):
   if not self.w.jobs:return
   time.sleep(.02)
  self.fail('任务未退出')
 def test_draft_no_scan_activate_persist_and_dedup(self):
  p=self.draft();self.assertIsNone(p['run']);self.assertFalse(self.m.store.events())
  self.w.plan(dict(id=p['id'],action='activate'));self.wait();r=self.w.records('plans')[0]['run'];self.assertEqual(r['checked'],1);self.assertEqual(len(r['matches']),1)
  self.w.check(p['id']);self.wait();self.assertEqual(len(self.m.store.events()),1)
  again=Monitor(Store(self.tmp.name),Market(),Notifier());self.assertEqual(again.workbench.records('plans')[0]['run']['checked'],1)
 def test_pause_cancels_and_rejects_old_result(self):
  p=self.draft();self.w.plan(dict(id=p['id'],action='activate'));self.wait();old=self.w.records('plans')[0];self.w.plan(dict(id=p['id'],action='pause'))
  self.assertFalse(self.w.publish(old['id'],old['revision'],{'status':'complete'}))
  with self.assertRaises(ValueError):self.w.check(p['id'])
 def test_remove_watch_also_prunes_saved_comparison(self):
  store=self.m.store
  store.add('159516','测试ETF')
  store.add('518880','另一只ETF')
  view=self.w.view(dict(codes=['159516','518880'],mode='compare'))
  store.event('159516','观察条件',now_cn().isoformat(),'既有观察','prior','仅记录')
  store.remove('159516')
  remaining=self.w.snapshot()['view']
  self.assertNotEqual(view['id'],remaining['id'])
  self.assertEqual(remaining['codes'],['518880'])
  self.assertEqual(remaining['mode'],'single')
  self.assertEqual(store.events('159516')[0]['body'],'既有观察')
 def test_view_not_favorite_and_note_roundtrip(self):
  v=self.w.view(dict(codes=['159516','518880'],mode='compare',period='week',indicators=['BOLL','VOL']));self.assertEqual(len(v['instruments']),2);self.assertFalse(self.m.store.watches())
  n=self.w.note(dict(title='结论',body='<script>test</script>',codes=['159516']));n2=self.w.note(dict(id=n['id'],title='修订',body='等待条件',codes=['159516']));self.assertEqual(n2['revision'],2);self.assertEqual(self.m.store.setting('workbench:note-history:'+n['id']+':1')['body'],n['body'])
  self.w.note(dict(id=n['id'],delete=True));self.assertFalse(self.w.records('notes'))
 def test_missing_data_not_no_match(self):
  self.assertIsNone(matches([dict(field='amount',op='>=',value=1)],{}));self.assertFalse(matches([dict(field='amount',op='>=',value=1)],{'amount':0}))
  for c in [[dict(field='arbitrary_python',op='>=',value=1)],[dict(field='amount',op='>=',value=float('nan'))]]:
   with self.assertRaises(ValueError):conditions_valid(c)
 def test_history_conditions_use_completed_days(self):
  today=now_cn().date()
  self.m.market.history=lambda code:[dict(date=(today-timedelta(days=100-i)).isoformat(),open=1.,close=1.,high=1.05,low=.95,volume=100.) for i in range(100)]+[dict(date=today.isoformat(),open=100.,close=100.,high=100.,low=100.,volume=100.)]
  p=self.w.plan(dict(title='历史指标',thesis='前日MA20距离',scope='codes',codes=['159516'],conditions=[dict(field='ma20_distance_pct',op='>=',value=2),dict(field='ma20_distance_pct',op='<=',value=4)],expires=today.isoformat(),activate=True));self.wait();r=self.w.records('plans')[0]['run'];self.assertEqual(len(r['matches']),1);self.assertAlmostEqual(r['matches'][0]['values']['ma20_distance_pct'],3.)
 def test_notification_cancelled_without_watchlist_dependency(self):
  p=self.draft();self.w.plan(dict(id=p['id'],action='activate'));self.wait();current=self.w.records('plans')[0]
  id=self.m.notify_event('518880','跟踪方案','测试','plan:'+p['id']+':'+str(current['revision'])+':518880:'+now_cn().date().isoformat(),True)
  self.w.plan(dict(id=p['id'],action='pause'));self.m.flush_notifications();self.assertEqual(next(e for e in self.m.store.events() if e['id']==id)['delivery'],'已取消')
 def test_plan_notification_can_deliver_without_favorite(self):
  p=self.draft();self.w.plan(dict(id=p['id'],action='activate'));self.wait();current=self.w.records('plans')[0];sent=[]
  self.m.notifier.send=lambda title,body:(sent.append((title,body)) or ('平台已接收','受控通道'))
  id=self.m.notify_event('518880','跟踪方案','测试通知','plan:'+p['id']+':'+str(current['revision'])+':518880:'+now_cn().date().isoformat(),True)
  self.m.flush_notifications();self.assertEqual(len(sent),1);self.assertEqual(next(e for e in self.m.store.events() if e['id']==id)['delivery'],'平台已接收');self.assertFalse(self.m.store.watches())
 def test_new_hits_merge_to_one_notification_per_scan(self):
  from unittest.mock import patch
  p=self.draft()
  with patch('etfmonitor.workbench.session',return_value='intraday'):
   # Explicit pool with several matching codes: one digest, individual records.
   p=self.w.plan(dict(id=p['id'],title='多个命中',thesis='合并通知',scope='codes',codes=['159516','518880','513120'],conditions=[dict(field='amount',op='>=',value=0)],expires=now_cn().date().isoformat(),notify=True,activate=True));self.wait()
   events=self.m.store.events();self.assertEqual(len([e for e in events if e['delivery']=='等待发送']),1);self.assertEqual(len([e for e in events if e['code'] is not None]),3)
   self.w.check(p['id']);self.wait();self.assertEqual(len(self.m.store.events()),4)
 def test_invalid_view_and_frequency(self):
  for v in [dict(codes=['159516','518880'],mode='single'),dict(codes=['159516'],indicators=['FAKE']),dict(codes=['159516'],period='wrong')]:
   with self.assertRaises(ValueError):self.w.view(v)
  with self.assertRaises(ValueError):self.w.plan(dict(title='全市场',thesis='test',scope='all',interval_seconds=30,conditions=[dict(field='amount',op='>=',value=1)],expires=now_cn().date().isoformat()))
 def test_partial_scope_and_expiry(self):
  self.w.universe.quotes=lambda codes:({},dict.fromkeys(codes,'断源'))
  p=self.draft(activate=True);self.wait();r=self.w.records('plans')[0]['run'];self.assertEqual(r['status'],'partial');self.assertEqual(r['unknown'],1);self.assertFalse(r['matches']);self.assertFalse(self.m.store.events())
 def test_all_market_pages_are_reported(self):
  class U:
   def __init__(self):
    import threading
    self.lock=threading.Lock()
   def catalogue(self):return dict(rows=[dict(code='159516',kind='etf'),dict(code='600487',kind='stock')],date=now_cn().date().isoformat(),counts={'sh':{'reported':1,'received':1},'sz':{'reported':1,'received':1}},source='受控完整目录')
   def quotes(_,codes):return ({c:self.m.market.quote(c) for c in codes},{})
  self.w.universe=U();p=self.w.plan(dict(title='全市场',thesis='验证类型与覆盖',scope='all',kind='etf',conditions=[dict(field='amount',op='>=',value=1)],expires=now_cn().date().isoformat(),activate=True));self.wait();r=self.w.records('plans')[0]['run'];self.assertEqual(r['total'],1);self.assertEqual(r['checked'],1);self.assertEqual(r['catalogue']['counts']['sz']['received'],1)
if __name__=='__main__':unittest.main()
