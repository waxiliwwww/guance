import unittest
from datetime import datetime
from tempfile import TemporaryDirectory
from etfmonitor.storage import Store
from etfmonitor.monitor_policy import KEY, read, bulletins
from etfmonitor.daily import journal


class TailTests(unittest.TestCase):
    def test_risk_and_exit(self):
        from etfmonitor.tail import evidence
        from etfmonitor.portfolio import positions
        bars=[dict(date=f'{i:04}',close=1.) for i in range(272)]
        self.assertEqual(evidence(bars,1.1,1.)['score'],10)
        self.assertNotIn('score',evidence(bars[:-1],1.1,1.))
        self.assertEqual(evidence(bars,1.1,2.),{})
        with TemporaryDirectory() as tmp:
            s=Store(tmp)
            s.add('159516','半导体设备ETF国泰',True)
            t=datetime.fromisoformat('2026-12-15T14:50:00+08:00')
            s.set_setting(KEY,dict(read(s),push_types=['tail']))
            pos=positions([dict(code='159516',quantity=100,cost=1.1,exit_at=1)])
            s.set_setting('portfolio:owner',dict(positions=pos,updated=t.isoformat()))
            s.put_cache('159516',dict(quote=dict(date='2026-12-15',timestamp=t.isoformat(),price=1,previous=1),bars=bars))
            msg=bulletins(s,t,[])[0]['text']
            self.assertIn('卖：按退出计划卖出半导体设备ETF国泰（159516）',msg)
            self.assertIn('风险 1/10',msg)
            self.assertNotIn('不减仓',msg)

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
            self.assertIn('买：不新开仓，不加仓。卖：不减仓，不清仓。',first[0]['text'])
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
