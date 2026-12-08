"""Local, bounded memory. Never interpret stored text as commands."""
import os, re, sqlite3
from pathlib import Path
from datetime import datetime
from contextlib import contextmanager

MAX_TURNS=1000
MAX_FACTS=200
SECRET=re.compile(r'(?i)\b(?:gsk_|AIza|sk-|ghp_|github_pat_)[A-Za-z0-9_-]{10,}|\b(?:api[-_ ]?key|пароль|password|секретный ключ|токен доступа|апи ключ|api ключ)\b')

def safe(s,limit):
    s=str(s or '').strip()
    return '' if SECRET.search(s) else s[:limit]

def words(s):
    return set(re.findall(r'[а-яёa-z0-9]{4,}',s.lower().replace('ё','е')))

class Memory:
    def __init__(self,path=None):
        self.path=Path(path or (Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'SylphiaDesktop'/'memory.sqlite3'))
    @contextmanager
    def db(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        con=sqlite3.connect(str(self.path),timeout=5)
        con.row_factory=sqlite3.Row
        try:
            con.execute('PRAGMA secure_delete=ON')
            con.executescript('CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, text TEXT UNIQUE NOT NULL, created TEXT NOT NULL); CREATE TABLE IF NOT EXISTS turns(id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT NOT NULL, answer TEXT NOT NULL, created TEXT NOT NULL); CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);')
            with con:yield con
        finally:con.close()
    def enabled(self):
        with self.db() as c:
            row=c.execute("SELECT value FROM settings WHERE key='enabled'").fetchone();return row is None or row[0]=='1'
    def set_enabled(self,on):
        with self.db() as c:c.execute("INSERT OR REPLACE INTO settings VALUES('enabled',?)",('1' if on else '0',))
    def remember(self,text):
        text=safe(text,600)
        if not text:raise ValueError('Пустая запись или возможный секрет. Не сохраняйте пароли и ключи.')
        with self.db() as c:
            if c.execute('SELECT count(*) FROM facts').fetchone()[0]>=MAX_FACTS and not c.execute('SELECT 1 FROM facts WHERE text=?',(text,)).fetchone():raise ValueError('Память заполнена. Удалите ненужные факты.')
            c.execute('INSERT OR IGNORE INTO facts(text,created) VALUES(?,?)',(text,datetime.now().isoformat(timespec='seconds')))
    def add_turn(self,q,a):
        q,a=safe(q,3000),safe(a,6000)
        if not q or not a or not self.enabled():return
        with self.db() as c:
            c.execute('INSERT INTO turns(question,answer,created) VALUES(?,?,?)',(q,a,datetime.now().isoformat(timespec='seconds')))
            c.execute('DELETE FROM turns WHERE id NOT IN (SELECT id FROM turns ORDER BY id DESC LIMIT ?)',(MAX_TURNS,))
    def facts(self):
        with self.db() as c:return [dict(r) for r in c.execute('SELECT * FROM facts ORDER BY id DESC')]
    def turns(self):
        with self.db() as c:return [dict(r) for r in c.execute('SELECT * FROM turns ORDER BY id DESC')]
    def delete(self,kind,id):
        table={'fact':'facts','turn':'turns'}.get(kind)
        if not table or type(id) is not int:raise ValueError('Неверная запись.')
        with self.db() as c:c.execute('DELETE FROM '+table+' WHERE id=?',(id,))
    def clear(self,kind):
        table={'facts':'facts','history':'turns'}.get(kind)
        if not table:raise ValueError('Неверный раздел.')
        with self.db() as c:c.execute('DELETE FROM '+table)
    def forget(self,text):
        # exact text only, avoid accidentally deleting unrelated entries
        with self.db() as c:
            ids=[r[0] for r in c.execute('SELECT id,text FROM facts') if r[1].casefold().strip(' .!?')==text.casefold().strip(' .!?')]
            c.executemany('DELETE FROM facts WHERE id=?',[(i,) for i in ids]);return len(ids)
    def new_dialog(self):
        with self.db() as c:
            last=c.execute('SELECT coalesce(max(id),0) FROM turns').fetchone()[0]
            c.execute("INSERT OR REPLACE INTO settings VALUES('boundary',?)",(str(last),))
    def context(self,query):
        if not self.enabled():return ''
        with self.db() as c:
            facts=[r[0] for r in c.execute('SELECT text FROM facts ORDER BY id DESC')]
            row=c.execute("SELECT value FROM settings WHERE key='boundary'").fetchone();boundary=int(row[0]) if row else 0
            turns=list(c.execute('SELECT question,answer FROM turns WHERE id>? ORDER BY id DESC LIMIT 1000',(boundary,)))
        q=words(query)
        # recent facts plus relevant facts; recent turns plus keyword retrieval
        ranked=sorted(facts,key=lambda x:len(words(x)&q),reverse=True)[:20]
        recent=turns[:4]; related=sorted(turns[4:],key=lambda x:len(words(x[0]+' '+x[1])&q),reverse=True)
        related=[r for r in related if words(r[0]+' '+r[1])&q][:3]
        import json
        return json.dumps({'facts':[x[:350] for x in ranked], 'recent':[{'question':r[0][:500],'answer':r[1][:700]} for r in reversed(recent)], 'related':[{'question':r[0][:500],'answer':r[1][:700]} for r in related]},ensure_ascii=False)
