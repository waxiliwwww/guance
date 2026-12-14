import json,sys,tempfile,unittest,sqlite3
from pathlib import Path
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import evolution,evolution_cycle_store as cycles,learning_control as control

class LearningControlTests(unittest.TestCase):
 def test_undo_orders_original_changes_not_rollback_timestamp_and_is_idempotent(self):
  with tempfile.TemporaryDirectory() as t:
   r=Path(t);evolution.ingest(r,'qq','a','不要背我的资料')
   with closing(sqlite3.connect(r/'evolution/state.sqlite',isolation_level=None)) as db:db.execute('UPDATE versions SET created=100')
   # Restore previously validated versions, then exercise actual public undo path.
   with cycles._db(r) as db:
    a=db.execute("INSERT INTO versions(parent_id,cycle_id,rules,validation,action,created) VALUES(NULL,'a',?,'{}','apply',200)",(json.dumps({'scope':'dialogue','instruction':'直白说话','reason':'past accepted feedback'}),)).lastrowid
    b=db.execute("INSERT INTO versions(parent_id,cycle_id,rules,validation,action,created) VALUES(?,'b',?,'{}','apply',400)",(a,json.dumps({'scope':'dialogue','instruction':'少用比喻','reason':'past accepted feedback'}))).lastrowid
    db.execute('UPDATE current SET version_id=? WHERE id=1',(b,))
   evolution.ingest(r,'weixin','b','不要自我介绍')
   with closing(sqlite3.connect(r/'evolution/state.sqlite',isolation_level=None)) as db:db.execute('UPDATE versions SET created=300 WHERE id=2')
   self.assertIn('直白',cycles.context(r));self.assertIn('少用比喻',cycles.context(r))
   self.assertEqual(control.rollback(r,'undo-1')['route'],'automatic')
   self.assertIn('直白',cycles.context(r))
   self.assertTrue(control.rollback(r,'undo-1')['reused'])
   self.assertEqual(control.rollback(r,'undo-2')['route'],'preferences')
   self.assertNotIn('no_self_intro',[x['key'] for x in evolution.status(r)['rules']])
   self.assertEqual(control.rollback(r,'undo-3')['route'],'automatic')
   self.assertEqual(cycles.context(r),'')
   self.assertGreater(control.cancelled_before(r),0)

if __name__=='__main__':unittest.main()
