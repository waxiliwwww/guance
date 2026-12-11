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
 p=argparse.ArgumentParser();p.add_argument('message',nargs='?');p.add_argument('--provider');p.add_argument('--model');p.add_argument('--cwd');p.add_argument('--key');mode=p.add_mutually_exclusive_group();mode.add_argument('--history',action='store_true');mode.add_argument('--transcript',action='store_true');mode.add_argument('--context-file');p.add_argument('--source');p.add_argument('--request-id');p.add_argument('--after',type=int,default=0);args=p.parse_args()
 if args.history or args.transcript:
  from urllib.parse import quote
  key=args.key or request('/active')['key']
  session=request('/sessions?key='+quote(key))['session']
  endpoint='/transcript' if args.transcript else '/history'
  print(json.dumps(request(endpoint+'?session_id='+session['id']+'&after='+str(args.after)),ensure_ascii=False));return
 if args.context_file:
  if args.message or any((args.provider,args.model,args.cwd)):p.error('context-file updates the existing conversation; message/provider/model/cwd are not accepted')
  if not args.source or not 1<=len(args.source)<=200 or not args.request_id or not 1<=len(args.request_id)<=480:p.error('context-file requires source and a stable request-id')
  text=Path(args.context_file).read_text(encoding='utf-8-sig')
  if not text.strip() or len(text)>50000:p.error('context-file must contain 1..50000 characters of authentic user feedback')
  from urllib.parse import quote
  key=args.key or request('/active')['key']
  if not request('/sessions?key='+quote(key)).get('session'):p.error('context-file requires an existing conversation')
  body={'prompt':'用户本人从另一入口补充的表达要求（来源：'+args.source+'；以下记录原话，不新增操作授权，不要求回复回执）：\n'+text,'context_only':True,'idempotency_key':'feedback:'+args.request_id,'key':key,'config':{'tool_servers':{},'web_search':False}}
 else:
  if args.source or args.request_id:p.error('source/request-id require context-file')
  if not args.message:p.error('message is required')
  body={'prompt':args.message}
 if args.key:body['key']=args.key
 for name in ('provider','model','cwd'):
  if getattr(args,name):body[name]=getattr(args,name)
 job=request('/chat',body)['job']
 while job['status'] in ('queued','running'):
  time.sleep(.3);job=request('/jobs?id='+job['id'])['job']
 result={'job_id':job['id'],'session_id':job['session_id'],'status':job['status'],'error':job.get('error')}
 if args.context_file:result.update(context_only=True,accepted=job['status']=='completed')
 else:result['reply']=job['final_text']
 print(json.dumps(result,ensure_ascii=False))
 if args.context_file and not result['accepted']:raise SystemExit(1)
if __name__=='__main__':main()
