"""Frozen native-dialogue diagnostics. Results are evidence, never a style grade.

Keep this store under the private instance data root. Identical frozen inputs,
including failed/unknown runs, are reused. A deliberate extra sample needs an
explicit sample_tag; it is not an automatic retry or an independent holdout.
This is not a freshness check for changing market/news or other live sources.
The caller owns a short-lived RPC client and passes the real harness adapter.
Snapshot RPC methods here are Codex-specific; other harnesses need their own
snapshot implementation. Factory constructors must be inert, as in the registry.
"""
from dataclasses import asdict,replace
from contextlib import contextmanager
import hashlib,json,os,uuid
from pathlib import Path
import threading

def encode(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def digest(value):return hashlib.sha256(encode(value).encode()).hexdigest()

def prefix_through(thread,turn_id):
    prefix=[]
    for turn in thread['turns']:
        prefix.append(turn)
        if turn['id']==turn_id:return prefix
    raise ValueError('Requested boundary is absent from the original native history')

def messages(turns):
    return [{k:item.get(k) for k in ('type','text','content','phase')}
            for turn in turns for item in turn['items'] if item['type'] in ('userMessage','agentMessage')]

def _read(rpc,native):
    thread=rpc('thread/read',{'threadId':native,'includeTurns':False})['thread']
    if thread.get('id')!=native:raise ValueError('Native history read returned another thread')
    return thread

def _archived(thread):
    path=str(thread.get('path') or '').replace('\\','/').rstrip('/')
    return bool(path) and path.split('/')[-2:-1]==['archived_sessions']

def ensure_archived(rpc,native):
    """Native archive RPC itself is not idempotent; verify persisted state."""
    if _archived(_read(rpc,native)):return
    try:rpc('thread/archive',{'threadId':native})
    except Exception:
        if _archived(_read(rpc,native)):return
        raise
    if not _archived(_read(rpc,native)):raise ValueError('Native archive state was not confirmed')

@contextmanager
def forkable_source(rpc,source,idle_guard=None):
    """Temporary restore only within the caller's explicit idle/queue guard."""
    current=_read(rpc,source)
    if not _archived(current):
        yield rpc('thread/read',{'threadId':source,'includeTurns':True})['thread'];return
    if idle_guard is None:raise ValueError('Archived source requires an explicit idle/preparation guard')
    with idle_guard():
        current=_read(rpc,source)
        restored=_archived(current)
        try:
            if restored:
                reply=rpc('thread/unarchive',{'threadId':source})['thread']
                if reply.get('id')!=source:raise ValueError('Unarchive returned another thread')
            yield rpc('thread/read',{'threadId':source,'includeTurns':True})['thread']
        finally:
            if restored:ensure_archived(rpc,source)

def checked_fork(rpc,source,turn_id,original=None):
    """Caller prepares a forkable source and restores its lifecycle afterward.

    Do not silently unarchive an owner's chat here. For an archived source,
    prepare it only while idle and protected from new work (e.g. runtime drain).
    """
    original=original or rpc('thread/read',{'threadId':source,'includeTurns':True})['thread']
    prefix=prefix_through(original,turn_id)
    fork=rpc('thread/fork',{'threadId':source,'lastTurnId':turn_id,'excludeTurns':False})['thread']['id']
    if fork==source:raise ValueError('Native fork returned the source ID; refusing to run')
    try:
        copied=rpc('thread/read',{'threadId':fork,'includeTurns':True})['thread']['turns']
        if (len(copied)!=len(prefix) or not copied or copied[-1]['id']!=turn_id
                or messages(copied)!=messages(prefix)):
            raise ValueError('Native fork did not preserve the exact requested conversation prefix')
        return fork
    except BaseException as exc:
        # Never let a rejected test snapshot become a visible leftover chat.
        try:ensure_archived(rpc,fork)
        except Exception as cleanup:
            raise RuntimeError('Snapshot rejected; archive receipt unknown for test fork '+fork+': '+str(cleanup)) from exc
        raise

class NativeDialogueProbe:
    def __init__(self,directory=None,*,rpc,adapter_factory,idle_guard=None):
        if directory is None:
            from instance import discover
            directory=Path(discover(required=True)['data_root'])/'dialogue-research/native-probes'
        if not callable(rpc) or not callable(adapter_factory):raise ValueError('RPC and harness factory must be callable')
        self.directory=Path(directory);self.directory.mkdir(parents=True,exist_ok=True)
        self.rpc=rpc;self.adapter_factory=adapter_factory
        self.idle_guard=idle_guard

    def _save(self,path,value):
        temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
        try:
            temporary.write_text(encode(value),encoding='utf8');temporary.replace(path)
        finally:
            if temporary.exists():temporary.unlink()

    def run(self,source,through_turn,request,sample_tag='first',cancel=None):
        if request.native_session_id is not None:raise ValueError('Pass the source separately; never resume it as a trial')
        if request.images:raise ValueError('Frozen dialogue probe accepts text inputs only')
        original=self.rpc('thread/read',{'threadId':source,'includeTurns':True})['thread']
        prefix=prefix_through(original,through_turn)
        payload=asdict(request);payload['cwd']=str(request.cwd)
        if request.output_schema is not None:raise ValueError('Dialogue probe does not accept mutable output-schema files')
        base=request.config.get('provider_options',{}).get('model_instructions_file')
        adapter=self.adapter_factory();executable=getattr(adapter,'executable',None)
        executable_info=None
        if executable and Path(executable).is_file():
            stat=Path(executable).stat();executable_info={'size':stat.st_size,'mtime_ns':stat.st_mtime_ns}
        executor_files=('codex_appserver.py','codex.py','contracts.py','dialogue_probe.py')
        frozen={'source':source,'through_turn':through_turn,'source_messages':messages(prefix),'source_history_digest':digest(prefix),'source_turns':len(prefix),
                'request':payload,'effective_base':Path(base).read_text(encoding='utf-8-sig') if base else None,
                'harness':{'type':type(adapter).__module__+'.'+type(adapter).__qualname__,
                           'capabilities':getattr(adapter,'capabilities',{}),'executable':str(executable) if executable else None,'executable_info':executable_info},
                'executor':{name:hashlib.sha256((Path(__file__).parent/name).read_text(encoding='utf8').encode()).hexdigest() for name in executor_files},
                'sample_tag':sample_tag}
        key=digest(frozen);trial_directory=self.directory/key;path=trial_directory/'record.json'
        reserved={'fingerprint':key,'state':'reserved','frozen':frozen,'owner_pid':os.getpid(),'fork':None}
        try:
            trial_directory.mkdir()
        except FileExistsError:
            # A process may be between exclusive claim and atomic metadata save.
            # Missing receipt is unknown, not permission to run the model again.
            if not path.exists():return {'fingerprint':key,'state':'reserved_unknown','reused':True}
            return {**json.loads(path.read_text(encoding='utf8')),'reused':True}
        self._save(path,reserved)
        record=reserved;fork=None
        try:
            with forkable_source(self.rpc,source,self.idle_guard) as prepared:
                fork=checked_fork(self.rpc,source,through_turn,prepared)
                record={**record,'state':'prepared','fork':fork};self._save(path,record)
                ensure_archived(self.rpc,fork)
            record={**record,'state':'running','fork':fork};self._save(path,record)
            events=[]
            result=adapter.run(replace(request,native_session_id=fork),events.append,cancel or threading.Event())
            if result.native_session_id!=fork:
                record={**record,'result':asdict(result),'events':events}
                raise ValueError('Harness returned another native session; trial result rejected')
            record={**record,'state':result.status,'result':asdict(result),'events':events,'reused':False}
        except Exception as exc:
            record={**record,'state':'failed','error':type(exc).__name__+': '+str(exc),'reused':False}
        finally:
            if fork:
                try:ensure_archived(self.rpc,fork);record['archived']=True
                except Exception as exc:record['archived']=False;record['cleanup_error']=type(exc).__name__+': '+str(exc)
            self._save(path,record)
        return record
