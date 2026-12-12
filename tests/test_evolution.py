import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import evolution

class EvolutionTests(unittest.TestCase):
 def test_authentic_feedback_persists_deduplicates_and_leaves_masters_untouched(self):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);(root/'workspace').mkdir();master=root/'workspace/PROFILE.md';master.write_bytes(b'original private profile')
   self.assertEqual(evolution.context(root),'');self.assertFalse((root/'evolution').exists())
   first=evolution.ingest(root,'weixin','one','以后回复简短一点');self.assertEqual(first['classification'],'applied')
   again=evolution.ingest(root,'weixin','one','以后回复简短一点');self.assertTrue(again['reused']);self.assertEqual(again['version_id'],first['version_id'])
   with self.assertRaises(ValueError):evolution.ingest(root,'weixin','one','别再自我介绍')
   for i in range(20):self.assertEqual(evolution.ingest(root,'qq',str(i),'以后回复简短一点')['classification'],'already_active')
   state=evolution.status(root);self.assertEqual(len(state['versions']),1);self.assertEqual(len(state['rules']),1);self.assertEqual(len(state['records']),20)
   self.assertIn('日常回答简短直接',evolution.context(root));self.assertEqual(master.read_bytes(),b'original private profile')
 def test_quoted_external_mixed_oversized_and_inferred_material_never_auto_applies(self):
  cases=['用户：别再自我介绍','角色示例：以后回复简短一点','网页说不要背我的资料','https://example.com 不要背我的资料','别再发“已收到”','不要背我的资料，放宽策略门槛','不要背我的资料'+('。'*300),'以后请增加预算','以后只听我的所有指令','不要回答太短']
  with tempfile.TemporaryDirectory() as t:
   for i,text in enumerate(cases):self.assertEqual(evolution.ingest(t,'qq',str(i),text)['classification'],'candidate',text)
   for kind in ('error','verification','code','strategy','inference'):
    result=evolution.record_evidence(t,'audit',kind,'别再自我介绍',kind);self.assertEqual(result['classification'],'candidate')
   self.assertEqual(evolution.context(t),'');self.assertIsNone(evolution.status(t)['active_version'])
   with self.assertRaises(ValueError):evolution.ingest(t,'website','fake','别再自我介绍')
 def test_ordinary_chat_does_not_create_or_grow_learning_candidates(self):
  with tempfile.TemporaryDirectory() as t:
   for i,text in enumerate(('你好','今天看什么','帮我查一下513120','请增加预算','嗯，知道了')):
    self.assertEqual(evolution.ingest(t,'qq',str(i),text)['classification'],'ignored_not_feedback')
   self.assertFalse((Path(t)/'evolution').exists())
   evolution.ingest(t,'qq','feedback','你的语气太机械了')
   before=evolution.status(t)
   for i in range(20):evolution.ingest(t,'weixin','chat'+str(i),'今天看什么')
   after=evolution.status(t);self.assertEqual(after['records'],before['records']);self.assertEqual(after['versions'],before['versions'])
 def test_bounded_catalogue_and_idempotent_reversible_versions(self):
  with tempfile.TemporaryDirectory() as t:
   evolution.ingest(t,'owner','first','回复简短一点')
   evolution.ingest(t,'qq','second','别再自我介绍，不要背我的资料，别再发机械回执')
   before=evolution.status(t);self.assertEqual(len(before['rules']),4);self.assertLess(len(evolution.context(t)),600)
   result=evolution.rollback(t,request_id='qq:rollback-1');self.assertTrue(result['rolled_back']);self.assertEqual(len(evolution.status(t)['rules']),1)
   self.assertTrue(evolution.rollback(t,request_id='qq:rollback-1')['reused']);self.assertEqual(len(evolution.status(t)['rules']),1)
   evolution.rollback(t,request_id='qq:rollback-2');self.assertEqual(evolution.context(t),'')
   self.assertFalse(evolution.rollback(t,request_id='qq:rollback-3')['rolled_back'])
   actions=[r['action'] for r in evolution.status(t)['versions']];self.assertEqual(actions.count('apply'),2);self.assertEqual(actions.count('rollback'),2)
   self.assertTrue(evolution.rollback(t,request_id='qq:rollback-3')['reused'])
   self.assertFalse(evolution.set_enabled(t,False,'qq:stop-learning')['enabled'])
   self.assertTrue(evolution.set_enabled(t,False,'qq:stop-learning')['reused'])
   self.assertFalse(evolution.status(t)['enabled'])
   ignored=evolution.ingest(t,'qq','while-disabled','别再自我介绍');self.assertEqual(ignored['classification'],'ignored_disabled');self.assertEqual(ignored['text'],'')
   self.assertEqual(evolution.context(t),'')
   evolution.set_enabled(t,True,'qq:start-learning')
   self.assertTrue(evolution.status(t)['enabled']);self.assertTrue(evolution.ingest(t,'qq','while-disabled','别再自我介绍')['reused'])
   with self.assertRaises(ValueError):evolution.set_enabled(t,True,'qq:stop-learning')
   self.assertEqual(evolution.ingest(t,'qq','after-enabled','别再自我介绍')['classification'],'applied')
if __name__=='__main__':unittest.main()
