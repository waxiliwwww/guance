"""Model-independent conversation storage, shared by the owner's channels."""
import sqlite3,time
from contextlib import closing
from pathlib import Path
from paths import DATA
DB=DATA/'conversation.sqlite'
def connect():
 DB.parent.mkdir(parents=True,exist_ok=True)
 db=sqlite3.connect(DB,timeout=20)
 db.execute('CREATE TABLE IF NOT EXISTS turns(channel TEXT,message_id TEXT,user TEXT,assistant TEXT,created REAL,PRIMARY KEY(channel,message_id))')
 return db
def record(channel,identity,user,assistant,created=None):
 with closing(connect()) as db:
  with db:db.execute('INSERT OR IGNORE INTO turns VALUES (?,?,?,?,?)',(channel,str(identity),user,assistant,created or time.time()))
def recent():
 with closing(connect()) as db:rows=db.execute('SELECT channel,user,assistant FROM turns ORDER BY created DESC LIMIT 6').fetchall()[::-1]
 return [dict(role=role,text=text,channel=c) for c,u,a in rows for role,text in [('user',u),('assistant',a)] if text]
