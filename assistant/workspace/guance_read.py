import sys,json,urllib.request
BASE='http://127.0.0.1:18765'
def get(path):
 with urllib.request.urlopen(BASE+path,timeout=20) as response:return json.load(response)
def read(args):
 cmd=args[0] if args else 'state'
 if cmd=='state':
  v=get('/api/state');return dict(server_time=v['server_time'],version=v['version'],watches=[dict(code=w['code'],name=w['name'],alert_enabled=w['enabled'],quote=w.get('data',{}).get('quote'),health=w.get('data',{}).get('health'),message=w.get('data',{}).get('message'),error_details=w.get('data',{}).get('error_details')) for w in v['watches']])
 if cmd not in ('research','overview') or len(args)!=2 or not(args[1].isascii() and args[1].isdigit() and len(args[1])==6):raise ValueError('Use state | research CODE | overview CODE')
 code=args[1]
 if cmd=='overview':return get('/api/overview?code='+code)
 v=get('/api/research/profile')
 if not v.get('available'):return v
 r=v['result'];return dict(code=code,claim=r['claim'],execution_allowed=False,risk_sizing=None,
  walk_forward=r['walk_forward']['per_asset'].get(code),selections=[s for s in r['walk_forward']['selections'] if s['code']==code],
  historical_candidates=[a for a in r['per_asset'] if a['code']==code and a['research_pass']],future_status='awaiting_future_data')
if __name__=='__main__':
 try:print(json.dumps(read(sys.argv[1:]),ensure_ascii=False))
 except Exception as e:print(json.dumps(dict(error=str(e)),ensure_ascii=False));sys.exit(1)
