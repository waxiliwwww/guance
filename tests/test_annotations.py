import unittest,tempfile
from datetime import timedelta
from etfmonitor.storage import Store
from etfmonitor.service import Monitor
from etfmonitor.market import now_cn
class N:
 def configured(self):return False
class AnnotationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.m=Monitor(Store(self.tmp.name),None,N());self.day=now_cn().date().isoformat();self.m.store.put_cache('159516',dict(quote=dict(previous=1.,date=self.day,timestamp=self.day+'T15:00:00+08:00')))
 def tearDown(self):self.tmp.cleanup()
 def zone(self,**kw):return self.m.annotations.save(dict(code='159516',kind='entry_zone',title='买入关注',body='回踩区间后需量价确认',basis='change_pct',low=-1.5,high=-1.,reference_date=self.day,**kw))
 def test_frozen_basis_and_restart(self):
  a=self.zone();self.m.store.put_cache('159516',dict(quote=dict(previous=2.,date=self.day,timestamp=self.day+'T15:00:00+08:00')));self.assertEqual(self.m.annotations.list()[0]['previous'],1.)
  new=Monitor(Store(self.tmp.name),None,N());self.assertEqual(new.annotations.list()[0],a);self.assertFalse(self.m.store.events())
 def test_news_requires_source_and_real_time(self):
  base=dict(code='159516',kind='news',title='公告',body='相关消息，不推断确定因果',source_url='https://example.com/disclosure',published_at=now_cn().isoformat())
  for key,value in [('source_url','javascript:alert(1)'),('published_at',self.day+'T09:30:00'),('published_at',(now_cn()+timedelta(days=1)).isoformat())]:
   with self.assertRaises(ValueError):self.m.annotations.save({**base,key:value})
  a=self.m.annotations.save(base);self.assertEqual(a['source_url'],base['source_url'])
 def test_update_delete_and_invalid_range(self):
  a=self.zone();b=self.zone(id=a['id']);self.assertEqual(b['revision'],2);self.m.annotations.save(dict(id=a['id'],delete=True));self.assertFalse(self.m.annotations.list())
  with self.assertRaises(ValueError):self.m.annotations.save(dict(code='159516',kind='support',title='bad',body='bad',low=2,high=1))
  with self.assertRaises(ValueError):self.zone(expires='2000-01-01')
if __name__=='__main__':unittest.main()
