import unittest
from datetime import datetime
from tempfile import TemporaryDirectory
from etfmonitor.storage import Store
from etfmonitor.monitor_policy import KEY, read, bulletins
from etfmonitor.daily import journal


class TailTests(unittest.TestCase):
    def test_pool_and_ratings(self):
        from etfmonitor.opportunities import register,calls
        from etfmonitor.dashboard import pool_update
        from etfmonitor.tail import action_lines
        with TemporaryDirectory() as tmp:
            s=Store(tmp)
            t=datetime.fromisoformat('2026-12-17T09:25:05+08:00')
            register(s,'partial',t.isoformat(),'515050','strong','fixture')
            s.set_setting('fixture',dict(picks=[dict(code='515050',name='通信ETF华夏',relative5=.03,relative20=.06)]))
            pool,changes=pool_update(s,t)
            self.assertIn('通信ETF华夏（515050）',changes[-1])
            self.assertIn('跑赢',changes[-1])
            s.set_setting('opening:v1:2026-12-17',dict(pool=pool,created=t.isoformat()))
            later=t.replace(hour=14)
            self.assertEqual(pool_update(s,later)[1],[])
            key,row=calls(s)[0]
            s.set_setting(key,dict(row,outcome=dict(change=.02,benchmark=.03)))
            self.assertIn('五日到期，相对沪深300ETF（510300）-1.00',pool_update(s,later)[1][-1])
            row=dict(name='通信ETF华夏',code='515050',live=dict(reason='无已验证策略',sell_text='未持有'))
            self.assertNotIn('★',action_lines([row])[0])
            self.assertEqual(len(action_lines([row,dict(row,name='半导体设备ETF国泰',code='159516')])),2)
            row['live']['reason']='已偏离开盘价，不追'
            self.assertTrue(action_lines([row])[0].startswith('通信ETF华夏（515050） ★★☆☆☆'))

    def test_opening_auction_and_no_close(self):
        with TemporaryDirectory() as tmp:
            s=Store(tmp)
            s.add('159516','半导体设备ETF国泰',True)
            t=datetime.fromisoformat('2026-12-17T09:25:05+08:00')
            s.set_setting(KEY,dict(read(s),push_types=['morning','close']))
            s.set_setting('portfolio:owner',dict(updated=t.isoformat(),positions=[dict(code='159516',quantity=300,exit_at=1)]))
            s.put_cache('159516',dict(quote=dict(date='2026-12-17',open=.99,previous=1,timestamp=t.isoformat())))
            self.assertFalse(bulletins(s,t.replace(minute=15),[]))
            msg=bulletins(s,t,[])[0]
            self.assertIn('竞价 -1.00%',msg['text'])
            self.assertIn('开盘复核',msg['text'])
            self.assertEqual(msg,bulletins(s,t.replace(second=25),[])[0])
            self.assertFalse(bulletins(s,t.replace(hour=15,minute=10),[]))
            self.assertFalse(bulletins(s,t.replace(minute=30),[]))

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
            s.set_setting(KEY,dict(read(s),push_types=['tail','close']))
            pos=positions([dict(code='159516',quantity=100,cost=1.1,exit_at=1)])
            s.set_setting('portfolio:owner',dict(positions=pos,updated=t.isoformat()))
            s.put_cache('159516',dict(quote=dict(date='2026-12-15',timestamp=t.isoformat(),price=1,previous=1),bars=bars))
            msg=bulletins(s,t,[])[0]['text']
            self.assertIn('已触及退出线 +0.00%，先核对可卖份额',msg)
            self.assertNotIn('★',msg)
            self.assertNotIn('不减仓',msg)

    def test_intraday_receipts_and_fallback(self):
        from pathlib import Path
        from unittest.mock import patch
        from datetime import timedelta
        import sqlite3
        with TemporaryDirectory() as tmp,patch.dict('os.environ',PERSONAL_AGENT_DATA_DIR=tmp):
            s=Store(tmp)
            s.add('159516','半导体设备ETF国泰',True)
            s.set_setting(KEY,dict(read(s),push_types=['tail','close']))
            t=datetime.fromisoformat('2026-12-16T10:25:00+08:00')
            late=t.replace(hour=14,minute=50,second=0)
            def price(at,px):
                s.put_cache('159516',dict(quote=dict(date='2026-12-16',timestamp=at.isoformat(),price=px,previous=1)))
            folder=Path(tmp)/'monitor-state'
            folder.mkdir()
            from contextlib import closing
            with closing(sqlite3.connect(folder/'delivery.sqlite')) as db:
                db.execute('CREATE TABLE delivery(id,channel,status,updated)')
                def receipt(key,channel,status='sent',at=t):
                    db.execute('INSERT INTO delivery VALUES (?,?,?,?)',(key,channel,status,at.timestamp()))
                    db.commit()
                receipt('brief-day-morning','qq')
                receipt('goal-result:1','weixin')
                receipt('digest-old','qq',at=t-timedelta(days=1))
                receipt('digest-failed','qq','rejected')
                price(late,1.1)
                self.assertEqual(bulletins(s,late,[])[0]['id'],'brief-2026-12-16-close')
                receipt('digest-real','weixin')
                self.assertEqual(bulletins(s,late,[])[0]['type'],'close')
                receipt('brief-2026-12-16-close','weixin',at=late)
                self.assertFalse(bulletins(s,late,[]))
                s.set_setting('portfolio:owner',dict(positions=[dict(code='159516',quantity=300,available=300,exit_at=1)],updated=t.isoformat()))
                price(t,1.05)
                self.assertFalse(bulletins(s,t,[]))
                price(t,1)
                alert=bulletins(s,t,[])[0]
                self.assertIn('实盘建议 · 盘中',alert['text'])
                self.assertIn('半导体设备ETF国泰（159516） ★★★★★',alert['text'])
                self.assertIn('清仓',alert['text'])
                self.assertEqual(bulletins(s,t,[])[0],alert)
                receipt(alert['id'],'qq')
                db.execute("DELETE FROM delivery WHERE id='digest-real'")
                db.commit()
                self.assertFalse(bulletins(s,t,[]))
                price(late,1.05)
                self.assertFalse(bulletins(s,late,[]))
                price(late,1)
                s.set_setting('portfolio:owner',dict(positions=[dict(code='159516',quantity=300,available=300,exit_at=1.02)],updated=late.isoformat()))
                self.assertNotEqual(bulletins(s,late,[])[0]['id'],alert['id'])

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
            s.set_setting(KEY,dict(read(s),push_types=['tail','close']))
            self.assertFalse(bulletins(s,t.replace(minute=49),[]))
            first=bulletins(s,t,[])
            self.assertIn('不买，卖出需核对今天的持仓',first[0]['text'])
            s.put_cache('159516',{})
            self.assertEqual(first,bulletins(s,t.replace(second=20),[]))
            self.assertFalse(bulletins(s,t.replace(minute=51),[]))
            self.assertFalse(bulletins(s,t.replace(minute=57),[]))
            s.set_setting('assistant:push_paused',True)
            self.assertFalse(bulletins(s,t,[]))
            s.set_setting('node_brief:2026-12-15:15:10',dict(summary=[],highlights=[],context_lines=[],
                quotes=[dict(q,code='159516',price=1.01,timestamp='2026-12-15T15:00:00+08:00')]))
            row=journal(s,'2026-12-15')['tail']
            self.assertEqual(row['review'][0]['close'],1.01)
            self.assertEqual(row['text'],first[0]['text'])
