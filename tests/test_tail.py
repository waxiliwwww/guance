import unittest
from datetime import datetime
from tempfile import TemporaryDirectory
from etfmonitor.storage import Store
from etfmonitor.monitor_policy import KEY, read, bulletins
from etfmonitor.daily import journal


class TailTests(unittest.TestCase):
    def test_once_and_journal(self):
        with TemporaryDirectory() as tmp:
            from types import SimpleNamespace
            from etfmonitor.proactive import Proactive
            s = Store(tmp)
            Proactive(SimpleNamespace(store=s))
            s.add('159516','半导体设备ETF国泰',True)
            t = datetime.fromisoformat('2026-12-15T14:50:00+08:00')
            q = dict(date='2026-12-15',timestamp=t.isoformat(),price=1,previous=1)
            s.put_cache('159516',dict(quote=q))
            self.assertFalse(bulletins(s,t,[]))
            s.set_setting(KEY,dict(read(s),push_types=['tail']))
            self.assertFalse(bulletins(s,t.replace(minute=49),[]))
            first=bulletins(s,t,[])
            self.assertIn('不新开仓',first[0]['text'])
            s.put_cache('159516',{})
            self.assertEqual(first,bulletins(s,t.replace(minute=51),[]))
            self.assertFalse(bulletins(s,t.replace(minute=57),[]))
            s.set_setting('assistant:push_paused',True)
            self.assertFalse(bulletins(s,t,[]))
            s.set_setting('node_brief:2026-12-15:15:10',dict(summary=[],highlights=[],context_lines=[],
                quotes=[dict(q,code='159516',price=1.01,timestamp='2026-12-15T15:00:00+08:00')]))
            row=journal(s,'2026-12-15')['tail']
            self.assertEqual(row['review'][0]['close'],1.01)
            self.assertEqual(row['text'],first[0]['text'])
