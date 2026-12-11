"""Isolated API process: public network denied, only local MCP/browser traffic allowed."""
import argparse,socket,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from etfmonitor.service import Monitor
from etfmonitor.storage import Store
from etfmonitor.market import TencentMarket
from etfmonitor.server import make_server

p=argparse.ArgumentParser();p.add_argument('--data');p.add_argument('--datasets');a=p.parse_args()
connect=socket.create_connection
def local_only(address,*args,**kwargs):
    if address[0] not in ('127.0.0.1','localhost','::1'):raise OSError('验收进程已禁止公网连接')
    return connect(address,*args,**kwargs)
socket.create_connection=local_only
class Silent:
    def configured(self):return False
    def send(self,*args):raise AssertionError('No external notifications in offline acceptance')
m=Monitor(Store(a.data),TencentMarket(),Silent(),a.datasets)
server=make_server(m,18767)
try:server.serve_forever()
finally:m.close();server.server_close()
