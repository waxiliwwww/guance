"""Explicit private instance backup/restore; accounts and channel bindings reconnect."""
from contextlib import closing
import argparse,hashlib,json,os,shutil,sqlite3,stat,tempfile,zipfile
from pathlib import Path,PurePosixPath

FILES=('conversation.sqlite','agent-runtime/runtime.sqlite','agent-runtime/channel-state.sqlite','agent-runtime/dialogue.json','agent-runtime/skills.json')
TREES=('workspace','dialogue','dialogue-research','verification','research-maintenance','evolution')
MAX_BYTES=2*1024**3

def digest(data):return hashlib.sha256(data).hexdigest()

def safe_name(name):
 p=PurePosixPath(name)
 if not name or '\\' in name or p.is_absolute() or any(x in ('','..','.') or ':' in x for x in name.split('/')):raise ValueError('Unsafe archive path')
 if any(x.rstrip(' .')!=x or any(c in x for c in '<>\"|?*') or x.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]} for x in p.parts):raise ValueError('Unsafe cross-platform archive name')
 if p.parts[0] not in ('assistant','research-ledger'):raise ValueError('Unexpected archive root')
 return p

def snapshot_file(source,target):
 target.parent.mkdir(parents=True,exist_ok=True)
 if source.suffix in ('.sqlite','.db'):
  original=sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)
  try:
   if source.name=='runtime.sqlite' and original.execute("SELECT 1 FROM jobs WHERE status IN ('queued','running') LIMIT 1").fetchone():raise ValueError('Drain/stop runtime before exporting active or queued jobs')
   backup=sqlite3.connect(target)
   try:original.backup(backup);assert backup.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
   finally:backup.close()
  finally:original.close()
 else:shutil.copy2(source,target)

def export_instance(root,repo,out,instance_id='personal-owner'):
 root=Path(root).resolve();repo=Path(repo).resolve();out=Path(out).resolve()
 if not root.is_dir() or out.exists():raise ValueError('Missing source or backup already exists')
 if out.is_relative_to(root):raise ValueError('Backup must be outside the source instance')
 sources=[]
 for rel in FILES:
  p=root/rel
  if p.is_file():sources.append((p,'assistant/'+rel))
 for tree in TREES:
  p=root/tree
  if p.exists():
   for f in p.rglob('*'):
    if f.is_symlink():raise ValueError('Refusing symbolic links in private data')
    if f.is_file() and not any(x in ('__pycache__','.git','.venv','node_modules') for x in f.parts) and f.suffix not in ('.pyc','.wal','.shm') and not f.name.endswith(('-wal','-shm')):sources.append((f,'assistant/'+f.relative_to(root).as_posix()))
 ledger=repo/'data/research-ledger'
 if ledger.exists():
  for f in ledger.rglob('*'):
   if f.is_symlink():raise ValueError('Refusing ledger symbolic links')
   if f.is_file() and not f.name.endswith(('-wal','-shm')):sources.append((f,'research-ledger/'+f.relative_to(ledger).as_posix()))
 if not any(name=='assistant/workspace/PROFILE.md' for _,name in sources):raise ValueError('Source profile missing')
 with tempfile.TemporaryDirectory() as temp:
  stage=Path(temp);manifest={'version':1,'instance_id':instance_id,'source_root':str(root),'source_repo':str(repo),'files':{},'privacy':'Private unencrypted archive; conversation and custom files may contain secrets. No account login or channel binding files are selected.'}
  for f,name in sources:
   if f.is_symlink():raise ValueError('Refusing symbolic file')
   safe_name(name);target=stage/name;snapshot_file(f,target);raw=target.read_bytes();manifest['files'][name]={'sha256':digest(raw),'bytes':len(raw)}
  if sum(v['bytes'] for v in manifest['files'].values())>MAX_BYTES:raise ValueError('Private export exceeds supported archive limit')
  out.parent.mkdir(parents=True,exist_ok=True)
  # Exclusive create: accidental re-export must never replace a prior backup.
  with out.open('xb') as stream:
   with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as z:
    z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
    for name in manifest['files']:z.write(stage/name,name)
 return {'archive':str(out),'sha256':digest(out.read_bytes()),'files':len(manifest['files']),'reconnect':['model_login','weixin','qq']}

def relocate(value,old_root,new_root,old_repo,new_repo):
 if isinstance(value,str):
  for old,new in ((old_root,new_root),(old_repo,new_repo)):
   value=value.replace(old,new).replace(old.replace('\\','/'),new.replace('\\','/'))
  return value
 if isinstance(value,list):return [relocate(v,old_root,new_root,old_repo,new_repo) for v in value]
 if isinstance(value,dict):return {k:relocate(v,old_root,new_root,old_repo,new_repo) for k,v in value.items()}
 return value

def import_instance(archive,repo,locator):
 archive=Path(archive).resolve();repo=Path(repo).resolve();locator=Path(locator).resolve();target=repo/'data/assistant';ledger=repo/'data/research-ledger'
 if target.exists() or ledger.exists() or locator.exists():raise ValueError('Refusing to overwrite an existing instance, ledger or locator')
 repo.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(dir=repo,prefix='.instance-import-') as temp:
  stage=Path(temp)
  with zipfile.ZipFile(archive) as z:
   infos=z.infolist();names=[i.filename for i in infos]
   if len(names)!=len(set(n.casefold() for n in names)) or sum(i.file_size for i in infos)>MAX_BYTES or len(names)>100000:raise ValueError('Duplicate or oversized archive')
   if 'manifest.json' not in names:raise ValueError('Missing manifest')
   manifest=json.loads(z.read('manifest.json'))
   if manifest.get('version')!=1 or set(names)!=set(manifest['files'])|{'manifest.json'}:raise ValueError('Archive manifest mismatch')
   for item in infos:
    if item.filename=='manifest.json':continue
    name=safe_name(item.filename)
    if stat.S_ISLNK(item.external_attr>>16) or item.is_dir():raise ValueError('Links/directories are not archive files')
    raw=z.read(item);expected=manifest['files'][item.filename]
    if len(raw)!=expected['bytes'] or digest(raw)!=expected['sha256']:raise ValueError('Archive hash mismatch')
    path=stage/str(name);path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
  for p in stage.rglob('*'):
   if p.suffix in ('.sqlite','.db'):
    with closing(sqlite3.connect(p)) as db:
     if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Invalid database backup')
  old_root=manifest['source_root'];old_repo=manifest['source_repo']
  for rel in ('agent-runtime/dialogue.json','agent-runtime/skills.json','research-maintenance/registered.json'):
   p=stage/'assistant'/rel
   if p.exists():p.write_text(json.dumps(relocate(json.loads(p.read_text(encoding='utf-8-sig')),old_root,str(target),old_repo,str(repo)),ensure_ascii=False,indent=2),encoding='utf8')
  missing_skills=[]
  skill_path=stage/'assistant/agent-runtime/skills.json'
  if skill_path.exists():
   import re
   skills=json.loads(skill_path.read_text(encoding='utf8'))
   home=Path(os.environ.get('CODEX_HOME',str(Path.home()/'.codex'))).expanduser().resolve()
   for item in skills.get('skills',[]):
    name=item.get('name','')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',name) or name in ('.','..'):raise ValueError('Invalid migrated skill name')
    entry=home/'skills'/name/'SKILL.md';item['path']=str(entry)
    item['enabled']=entry.is_file()
    if not item['enabled']:
     missing_skills.append(name);item['migration_note']='Install this skill on the receiving machine before enabling'
   skill_path.write_text(json.dumps(skills,ensure_ascii=False,indent=2),encoding='utf8')
  maintenance=stage/'assistant/research-maintenance/settings.json'
  requires_snapshot=(stage/'assistant/research-maintenance/registered.json').exists() or maintenance.exists()
  if requires_snapshot:
   maintenance.parent.mkdir(parents=True,exist_ok=True)
   settings=json.loads(maintenance.read_text(encoding='utf8')) if maintenance.exists() else {}
   settings['auto_repair']=False
   settings['migration_note']='Research snapshots are not in this personal archive; restore and verify them before enabling model auto_repair. Existing registrations and sample ledger remain reserved.'
   maintenance.write_text(json.dumps(settings,ensure_ascii=False,indent=2),encoding='utf8')
  database=stage/'assistant/agent-runtime/runtime.sqlite'
  if database.exists():
   with closing(sqlite3.connect(database)) as db:
    for identity,provider,cwd,config in db.execute('SELECT id,provider,cwd,config FROM sessions').fetchall():
     updated=relocate(json.loads(config),old_root,str(target),old_repo,str(repo));new_cwd=relocate(cwd,old_root,str(target),old_repo,str(repo))
     db.execute('UPDATE sessions SET cwd=?,config=?,native_session_id=NULL WHERE id=?',(new_cwd,json.dumps(updated),identity))
     # Existing handover detects the provider transition and replays public history.
     db.execute("INSERT INTO harness_changes(session_id,old_provider,new_provider,cwd,created) VALUES (?,?,?,?,datetime('now'))",(identity,'migration-source',provider,new_cwd))
    db.execute('DELETE FROM harness_bindings')
    db.execute("UPDATE jobs SET status='interrupted',error='Migration retained task; no automatic replay' WHERE status IN ('queued','running')")
    # Past outputs/prompts/events stay byte-for-byte historical; only executable config relocates.
    for identity,config in db.execute('SELECT id,config FROM jobs').fetchall():db.execute('UPDATE jobs SET config=? WHERE id=?',(json.dumps(relocate(json.loads(config),old_root,str(target),old_repo,str(repo))),identity))
    db.commit()
  # No account tokens or channel state are copied; the receiving install generates them.
  target.parent.mkdir(parents=True,exist_ok=True)
  os.rename(stage/'assistant',target)
  if (stage/'research-ledger').exists():os.rename(stage/'research-ledger',ledger)
  locator.parent.mkdir(parents=True,exist_ok=True)
  with locator.open('x',encoding='utf8') as stream:json.dump({'schema_version':1,'instance_id':manifest['instance_id'],'data_root':str(target),'code_root':str(repo/'assistant'),'runtime_url':'http://127.0.0.1:18882','default_session':'owner-default'},stream,ensure_ascii=False,indent=2)
 return {'data_root':str(target),'locator':str(locator),'logical_history':'preserved','native_session':'new native session with existing public-history handover','reconnect':['model_login','weixin','qq'],'missing_skills':missing_skills,'research_snapshot_restore_required':requires_snapshot,'model_auto_repair_enabled':False if requires_snapshot else None}

def main():
 p=argparse.ArgumentParser();sub=p.add_subparsers(dest='action',required=True)
 e=sub.add_parser('export');e.add_argument('--root',required=True);e.add_argument('--repo',required=True);e.add_argument('--out',required=True);e.add_argument('--instance-id',default='personal-owner')
 i=sub.add_parser('import');i.add_argument('--archive',required=True);i.add_argument('--repo',required=True);i.add_argument('--locator',required=True)
 a=vars(p.parse_args());action=a.pop('action');print(json.dumps(export_instance(**a) if action=='export' else import_instance(**a),ensure_ascii=False))
if __name__=='__main__':main()
