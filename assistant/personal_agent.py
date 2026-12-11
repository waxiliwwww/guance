"""Host-neutral client: run from any repository, using one installed instance."""
import argparse,json,time
from pathlib import Path
from urllib.request import Request,urlopen
from instance import discover

def request(path,body=None):
 instance=discover(required=True);token=(Path(instance['data_root'])/'agent-runtime/token').read_text(encoding='utf8').strip()
 req=Request(instance.get('runtime_url','http://127.0.0.1:18882')+path,data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
 with urlopen(req,timeout=20) as r:return json.load(r)

def main():
 p=argparse.ArgumentParser();p.add_argument('message',nargs='?');p.add_argument('--provider');p.add_argument('--model');p.add_argument('--cwd');p.add_argument('--key');mode=p.add_mutually_exclusive_group();mode.add_argument('--history',action='store_true');mode.add_argument('--transcript',action='store_true');p.add_argument('--after',type=int,default=0);args=p.parse_args()
 if args.history or args.transcript:
  from urllib.parse import quote
  key=args.key or request('/active')['key']
  session=request('/sessions?key='+quote(key))['session']
  endpoint='/transcript' if args.transcript else '/history'
  print(json.dumps(request(endpoint+'?session_id='+session['id']+'&after='+str(args.after)),ensure_ascii=False));return
 if not args.message:p.error('message is required')
 body={'prompt':args.message}
 if args.key:body['key']=args.key
 for name in ('provider','model','cwd'):
  if getattr(args,name):body[name]=getattr(args,name)
 job=request('/chat',body)['job']
 while job['status'] in ('queued','running'):
  time.sleep(.3);job=request('/jobs?id='+job['id'])['job']
 print(json.dumps({'job_id':job['id'],'session_id':job['session_id'],'status':job['status'],'reply':job['final_text'],'error':job.get('error')},ensure_ascii=False))
if __name__=='__main__':main()
