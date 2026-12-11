import argparse,json,sys,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pathlib import Path
from datetime import datetime
from etfmonitor.storage import Store
from etfmonitor.service import Monitor
from etfmonitor.market import TencentMarket,now_cn,INDEXES
from etfmonitor.notify import PushPlus
from etfmonitor.server import make_server
import etfmonitor.desk as desk
import etfmonitor.market as market
import etfmonitor.market_context as context
p=argparse.ArgumentParser();p.add_argument('--data');p.add_argument('--mode');a=p.parse_args();store=Store(a.data);today=os.environ.get('ETF_TEST_DAY') or now_cn().date().isoformat()
q=dict(code='159516',name='缓存验收ETF',kind='etf',price=1.02,previous=1.,open=1.,high=1.04,low=.99,volume=1000,amount=100000,date=today,timestamp=today+'T15:00:00+08:00',source='受控验收源')
store.add('159516',q['name']);store.put_cache('159516',dict(quote=q,quote_error='',health='正常'))
def get(url,encoding='utf-8'):
 mode=Path(a.mode).read_text().strip()
 if mode=='offline':raise OSError('受控断网')
 if 'qt.gtimg' in url:
  chunks=[]
  for code,name in INDEXES.items():
   f=['0']*40
   for i,v in {1:name,2:code[-6:],3:'100.02',4:'100',5:'100',6:'1000',30:today.replace('-','')+'150000',33:'101',34:'99',37:'10000'}.items():f[i]=v
   chunks.append('v_'+code+'="'+'~'.join(f)+'";')
  return ''.join(chunks)
 if '/minute/' in url:
  from urllib.parse import urlparse,parse_qs
  symbol=parse_qs(urlparse(url).query)['code'][0]
  samples=['0930 1.00 100','1000 1.02 200'] if symbol=='sz159516' else ['0930 100.00 100','1000 100.02 200']
  if mode=='recovered':samples.append('1500 1.03 300' if symbol=='sz159516' else '1500 100.03 300')
  return json.dumps(dict(data={symbol:dict(data=dict(date=today.replace('-',''),data=samples))}))
 if '/fqkline/' in url:
  return json.dumps(dict(data={'sz159516':dict(qfqday=[[today,'1.00','1.02','1.04','.99','1000']])}))
 raise OSError('受控接口未提供')
desk.get_text=get;market.get_text=get;context.get_text=get
m=Monitor(store,TencentMarket(),PushPlus(a.data))
def no_auction(code):raise ValueError('本验收不测试竞价')
m.desk.auction=no_auction
server=make_server(m,18767)
try:server.serve_forever()
finally:m.close();server.server_close()
