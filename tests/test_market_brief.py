import unittest
from unittest.mock import Mock,patch
from datetime import datetime
from etfmonitor import market_brief as m
from etfmonitor.monitor_policy import format_brief

DAY='2026-12-14'
AT=DAY+'T15:05:00+08:00'

def data():
    return dict(as_of=AT,universe={'a':'半导体设备','b':'通信设备'},market=dict(date=DAY,rows=[
        dict(symbol='sh000001',change_pct=.1,timestamp=AT),
        dict(symbol='sh000688',change_pct=-1.1,timestamp=AT)]),
        breadth=dict(date=DAY,up=68,down=32),
        groups={'半导体设备':dict(at=AT,pct=-2,flow=-9.62),'通信设备':dict(at=AT,pct=.38,flow=11.9)})

class BriefTests(unittest.TestCase):
    def test_chain_retains_survivor_replaces_only_failure(self):
        from etfmonitor.monitor_policy import followup,format_brief
        records={'node_brief:2026-12-16:09:15':dict(signals={'机会观察':['半导体','自动化设备']})}
        store=Mock()
        store.setting.side_effect=records.get
        r=dict(signals=dict(date='2026-12-16',机会观察=['通信设备','能源金属'],
               checked=['通信设备','能源金属','自动化设备','半导体'],qualified=['自动化设备','能源金属','通信设备']),
               sector_checks={'半导体':dict(flow=-5.59)},deep_analysis='无变化')
        r['thread']=followup(store,'2026-12-16','close',r)
        self.assertEqual(r['thread']['focus'],['自动化设备','通信设备'])
        self.assertIn('主力净流出5.59亿',format_brief(store,'2026-12-16','close',r))
        records['node_brief:2026-12-16:15:10']=r
        pre=followup(store,'2026-12-17','morning',r)
        self.assertEqual(pre['focus'],r['thread']['focus'])
        self.assertNotIn('能源金属',''.join(pre['lines']))
        r['signals']['checked'].remove('自动化设备')
        self.assertIn('数据不全',''.join(followup(store,'2026-12-17','morning',r)['lines']))

    def test_both_directions_late_headlines_and_negative_sign(self):
        late={'半导体设备':dict(at=DAY+'T21:00:00+08:00',title='出口管制')}
        lines,links=m.interpret(DAY,'close',data(),late,set(m.PEERS),AT)
        self.assertFalse(links)
        self.assertIn('68%',lines[0])
        self.assertIn('风险',lines[3]);self.assertIn('-9.62',lines[3])
        self.assertIn('机会观察',lines[2])
        self.assertIn('0/2',m.interpret('2026-12-15','close',data(),{},set(),AT)[0][0])
    def test_unbiased_industry_rank(self):
        snap=data()
        for i,name in enumerate(['其他甲','其他乙','电网','乘用车']):
            snap['universe'][str(i)]=name
            snap['groups'][name]=dict(at=AT,pct=i+1,flow=20+i)
        for codes in (set(),set(m.PEERS)):
            lines=m.interpret(DAY,'close',snap,{},codes,AT)[0]
            self.assertIn('乘用车',lines[2])
            self.assertIn('电网',lines[2])
            self.assertNotIn('通信设备',lines[2])
            self.assertEqual(any('自选关联' in x for x in lines),bool(codes))
    def test_morning_and_close(self):
        store=Mock()
        morning='2026-12-15T09:10:00+08:00'
        snap=dict(data(),as_of=morning,us={'纳指':1,'SOXX':-1},
                  news={'半导体设备':dict(at=DAY+'T21:00:00+08:00',title='出口许可')})
        store.setting.return_value=snap
        store.connect.return_value.__enter__=Mock(return_value=Mock())
        store.connect.return_value.__exit__=Mock(return_value=False)
        store.connect.return_value.__enter__.return_value.execute.return_value.fetchone.return_value=None
        r=dict(created=morning,issues=[dict(code='159516')])
        m.attach(store,'2026-12-15','morning',r)
        text=format_brief(store,'2026-12-15','morning',r)
        for word in ['隔夜','出口许可','上证 +','行业扫描']:self.assertNotIn(word,text)
        self.assertIn('停止跟踪',text)
        self.assertIn('半导体设备',text)
        store.setting.side_effect=[data(),dict(sector_checks={'通信设备':dict(flow=-2)})]
        r=dict(created=AT,quotes=[dict(code='515880')],summary=['本地结果'])
        m.attach(store,DAY,'close',r)
        self.assertIn('由净流出转为净流入',''.join(r['context_lines']))
        store.setting.side_effect=None
        store.setting.return_value={}
        self.assertNotIn('上证 +',format_brief(store,DAY,'close',r))
        r['deep_analysis']='无变化'
        self.assertEqual(format_brief(store,DAY,'close',r),'')
        r['deep_analysis']='上证涨1%，如果继续上涨再看。\n通信若资金转为净流出就移除。'
        text=format_brief(store,DAY,'close',r)
        self.assertNotIn('上证',text)
        self.assertIn('通信若',text)
    @patch('etfmonitor.market_brief.fetch')
    def test_invalid_and_future_sector_quotes(self,fetch):
        stamp=datetime.fromisoformat(AT)
        row=dict(f3=-2,f62=-962000000,f124=stamp.timestamp(),f12='BK1326',f14='半导体设备')
        fetch.return_value=dict(diff=[row,dict(row,f62='-'),dict(row,f124=stamp.timestamp()+100,f62=10)])
        self.assertEqual(m.sectors(stamp,{'BK1326':'半导体设备'})['半导体设备']['flow'],-9.62)
    @patch('etfmonitor.market_brief.capture')
    def test_collection_is_bounded(self,cap):
        cache={};store=Mock()
        store.setting.side_effect=cache.get
        store.set_setting.side_effect=cache.__setitem__
        for t in ['08:30','09:10','09:12','14:10','15:05','15:08','15:11']:
            m.collect(store,datetime.fromisoformat(DAY+'T'+t+':00+08:00'))
        self.assertEqual(cap.call_count,2)
