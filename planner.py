"""Local planner for Sylphia. Markdown stays in Obsidian; notification state in SQLite."""
import hashlib, os, re, sqlite3, tempfile, time
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
import obsidian_tools as vault
import interrupt_runtime as rt

WEEK='Расписание Сильфии.md'
DAYS=('понедельник','вторник','среда','четверг','пятница','суббота','воскресенье')
TASK=re.compile(r'^(\s*(?:[-*+]|\d+[.)])\s+\[)([ xX])(\]\s+)(.+)$')
EVENT=re.compile(r'^\s*(?:[-*+]\s+)?([01]?\d|2[0-3]):([0-5]\d)(?:\s*[-–—]\s*(?:[01]?\d|2[0-3]):[0-5]\d)?\s+(.+)$')
TEMPLATE='# Расписание Сильфии\n\n<!-- Под нужным днём добавляй строки вида: - 15:00 Занятие. -->\n\n'+'\n\n'.join('## '+d.capitalize() for d in DAYS)+'\n'

def root():
    if os.environ.get('SYLPHIA_OBSIDIAN','1')!='1':raise ValueError('Доступ к Obsidian отключён.')
    return vault.root_for(os.environ.get('SYLPHIA_VAULT') or vault.DEFAULT)

def digest(line):return hashlib.sha256(line.encode('utf-8')).hexdigest()

def visible_lines(text):
    fence=None; front=text.splitlines()[:1]==['---']
    for n,line in enumerate(text.splitlines()):
        if front:
            if n and line.strip() in ('---','...'):front=False
            continue
        m=re.match(r'^\s*(`{3,}|~{3,})',line)
        if m:
            if fence is None:fence=m[1][0]
            elif fence==m[1][0]:fence=None
            continue
        if fence is None:yield n,line

def event_row(line,day,path):
    m=EVENT.match(line)
    if not m:return None
    title=vault.clean(m[3]); when=datetime.combine(day,datetime.min.time()).replace(hour=int(m[1]),minute=int(m[2]))
    return {'time':when.strftime('%H:%M'),'text':title,'path':path,'at':when.isoformat()}

def daily(root,day):
    root=vault.root_for(root); tasks=[]; events=[]; files=[]
    for p in vault.notes(root):
        if not re.fullmatch(r'\d{4}\s*-\s*\d{1,2}\s*-\s*\d{1,2}|\d{1,2}\.\d{1,2}\.\d{4}',p.stem):continue
        try:
            if vault.selected_date(p.stem)!=day:continue
        except ValueError:continue
        rel=str(p.relative_to(root)); text=vault.read(p,root); files.append(rel)
        if text is None:continue
        for n,line in visible_lines(text):
            m=TASK.match(line)
            if m:
                tasks.append({'text':vault.clean(m[4]),'done':m[2]!=' ','path':rel,'line':n,'hash':digest(line)})
                if m[2]==' ':e=event_row(m[4],day,rel)
                else:e=None
            else:e=event_row(line,day,rel)
            if e:events.append(e)
    p=root/WEEK
    if p.is_file():
        text=vault.read(p,root)
        if text:
            section=''
            for _,line in visible_lines(text):
                h=re.match(r'^#{1,6}\s+(.+?)\s*#*$',line)
                if h:section=vault.norm(h[1]);continue
                if section==DAYS[day.weekday()]:
                    e=event_row(line,day,WEEK)
                    if e:events.append(e)
    unique={ (e['at'],vault.norm(e['text'])):e for e in reversed(events)}
    return {'date':day.isoformat(),'files':files,'tasks':tasks,'events':sorted(unique.values(),key=lambda x:x['at'])}

def create_template(root):
    root=vault.root_for(root); p=root/WEEK
    try:
        with p.open('x',encoding='utf-8') as f:f.write(TEMPLATE)
    except FileExistsError:pass
    if vault.linked(p) or not p.is_file():raise ValueError('Файл расписания недоступен.')
    return p

def set_task(root,row,done):
    root=vault.root_for(root); p=root/str(row['path'])
    if not p.resolve().is_relative_to(root) or p.suffix.lower()!='.md' or any(vault.linked(x) for x in [p,*[x for x in p.parents if x!=root and x.is_relative_to(root)]]):raise ValueError('Недопустимый файл задачи.')
    if not re.fullmatch(r'\d{4}\s*-\s*\d{1,2}\s*-\s*\d{1,2}|\d{1,2}\.\d{1,2}\.\d{4}',p.stem):raise ValueError('Можно менять задачи только в ежедневной заметке.')
    if p.stat().st_size>vault.MAX_BYTES:raise ValueError('Заметка слишком большая.')
    raw=p.read_bytes(); bom=raw.startswith(b'\xef\xbb\xbf'); text=raw.decode('utf-8-sig'); lines=text.splitlines(keepends=True); n=int(row['line'])
    if not 0<=n<len(lines):raise ValueError('Заметка изменилась. Обнови список.')
    line=lines[n].rstrip('\r\n'); m=TASK.match(line)
    if not m or digest(line)!=row['hash'] or n not in dict(visible_lines(text)):raise ValueError('Заметка изменилась. Обнови список.')
    if (m[2]!=' ')==bool(done):return 'Задача уже в нужном состоянии.'
    lines[n]=lines[n][:m.start(2)]+('x' if done else ' ')+lines[n][m.end(2):]
    updated=('\ufeff' if bom else '')+''.join(lines)
    # Preserve all other bytes; replace atomically after rechecking the original.
    fd,tmp=tempfile.mkstemp(prefix='.sylphia-',suffix='.tmp',dir=p.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(updated.encode('utf-8'));f.flush();os.fsync(f.fileno())
        rt.check()
        if p.read_bytes()!=raw:raise ValueError('Заметка изменилась. Обнови список.')
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    return 'Задача выполнена.' if done else 'Задача снова открыта.'

def finish(root,topic,day=None):
    rows=[r for r in daily(root,day or date.today())['tasks'] if not r['done']]; q=vault.norm(topic)
    if not q:return 'Назови точное название задачи.'
    if q.isdecimal() or q in NUM:
        n=number(q); matches=rows[n-1:n] if n>=1 else []
    else:
        matches=[r for r in rows if vault.norm(r['text'])==q]
        if not matches:matches=[r for r in rows if q in vault.norm(r['text'])]
    if len(matches)!=1:return 'Нет однозначного совпадения. Назови задачу точнее или выбери её в списке.'
    return set_task(root,matches[0],True)+' '+matches[0]['text']

def db_path():return Path(os.environ.get('LOCALAPPDATA',str(Path.home()))) / 'SylphiaDesktop' / 'planner.sqlite3'
def db():
    p=db_path();p.parent.mkdir(parents=True,exist_ok=True); c=sqlite3.connect(p,timeout=5)
    c.execute('CREATE TABLE IF NOT EXISTS alarms(id INTEGER PRIMARY KEY, at REAL NOT NULL, text TEXT NOT NULL, kind TEXT NOT NULL, sent INTEGER NOT NULL DEFAULT 0)')
    c.execute('CREATE TABLE IF NOT EXISTS delivered(key TEXT PRIMARY KEY, at REAL NOT NULL)');c.commit();return c

def add_alarm(when,text,kind='reminder'):
    text=str(text).strip()
    if not text or len(text)>400 or not datetime.now()<when<=datetime.now()+timedelta(days=366):raise ValueError('Укажи будущее время и название до 400 символов.')
    with closing(db()) as c, c:c.execute('INSERT INTO alarms(at,text,kind) VALUES(?,?,?)',(when.timestamp(),text,kind))
    return 'Сохранено: '+when.strftime('%d.%m %H:%M')+'. '+text

def alarms():
    with closing(db()) as c:return [{'id':i,'at':datetime.fromtimestamp(a).isoformat(timespec='seconds'),'text':s,'kind':k,'sent':bool(d)} for i,a,s,k,d in c.execute('SELECT id,at,text,kind,sent FROM alarms ORDER BY sent,at LIMIT 200')]
def delete_alarm(i):
    with closing(db()) as c,c:c.execute('DELETE FROM alarms WHERE id=?',(int(i),))
    return 'Напоминание удалено.'

def due(events,now=None):
    now=now or datetime.now(); stamp=now.timestamp(); out=[]
    with closing(db()) as c,c:
        c.execute('BEGIN IMMEDIATE'); c.execute('DELETE FROM delivered WHERE at<?',(stamp-86400*14,))
        for e in events:
            when=datetime.fromisoformat(e['at']); delta=(when-now).total_seconds()
            if not 0<=delta<=300:continue
            key=e.get('vault','')+'|'+e['at']+'|'+vault.norm(e['text'])
            if c.execute('INSERT OR IGNORE INTO delivered VALUES(?,?)',(key,stamp)).rowcount:
                mins=max(1,int((delta+59)//60)) if delta>0 else 0
                out.append(('Через '+str(mins)+' '+('минуту' if mins==1 else 'минуты' if mins in (2,3,4) else 'минут')+'. ' if mins else 'Сейчас. ')+e['text'])
        for i,a,s,k in c.execute('SELECT id,at,text,kind FROM alarms WHERE sent=0 AND at<=? ORDER BY at',(stamp,)).fetchall():
            c.execute('UPDATE alarms SET sent=1 WHERE id=?',(i,));out.append(('Таймер завершён. ' if k=='timer' else 'Напоминание. ')+s)
    return out

NUM={'один':1,'одну':1,'одна':1,'два':2,'две':2,'три':3,'четыре':4,'пять':5,'шесть':6,'семь':7,'восемь':8,'девять':9,'десять':10,'одиннадцать':11,'двенадцать':12,'тринадцать':13,'четырнадцать':14,'пятнадцать':15,'шестнадцать':16,'семнадцать':17,'восемнадцать':18,'девятнадцать':19,'двадцать':20,'тридцать':30,'сорок':40,'пятьдесят':50,'шестьдесят':60}
def number(s):
    if s.isdecimal() and len(s)<=6:return int(s)
    words=s.split()
    if not words or len(words)>2 or any(w not in NUM for w in words):raise ValueError('Назови число цифрами или простым числом.')
    if len(words)==2 and not (NUM[words[0]] in (20,30,40,50,60) and 1<=NUM[words[1]]<=9):raise ValueError('Не удалось распознать число.')
    return sum(NUM[w] for w in words)

def exact_intent(text):
    s=str(text).strip().rstrip('.!?').strip(); low=s.casefold().replace('ё','е')
    m=re.fullmatch(r'(?:выполнил(?:а)? задачу|отметь выполненной|отметь как выполненную|закрой задачу|задача выполнена|отметь задачу)\s+(?:задачу\s+)?(.+)',low)
    if m:return 'finish',m[1]
    if low in ('доброе утро','обзор дня','планы на день','что у меня сегодня'):return 'overview',''
    m=re.fullmatch(r'(?:(?:поставь|установи|запусти)\s+)?(таймер|напомни)\s+(?:на\s+|через\s+)(.+?)\s+(секунд[уы]?|минут[уы]?|час(?:а|ов)?)(?:[, :]+(.*))?',low)
    if m:return 'relative',m.groups()
    m=re.fullmatch(r'(?:(?:поставь|установи)\s+)?будильник\s+(?:на\s+)?(\d{1,2}[:.]\d{2})',low)
    if m:return 'alarm',m[1]
    m=re.fullmatch(r'напомни\s+(сегодня|завтра)\s+(?:в\s+)?(\d{1,2}[:.]\d{2})[, :]+(.+)',low)
    if m:return 'absolute',m.groups()
    if re.match(r'^(?:напомни через|(?:поставь |установи |запусти )?таймер на|(?:поставь |установи )?будильник на|отметь задачу|выполнил задачу)\b',low):return 'help',''
    return None


def intent(text):
    """Local, intent-oriented grammar. Preserve task descriptions; no cloud writes."""
    low=' '.join(str(text).casefold().replace('ё','е').strip(' .!?').split())
    low=re.sub(r'^(?:(?:пожалуйста|можешь(?: ли ты)?|можно|давай|мне нужно|я хочу|будь добра)[, ]+)+','',low)
    low=re.sub(r'[, ]+пожалуйста$','',low)
    if re.match(r'^(?:не |если |как (?:поставить|установить|отметить|открыть|добавить)|что такое )',low):return None
    if (low in ('список задач','список дел','мой день','планировщик','окно задач','окно расписания') or re.match(r'^(?:открой|открыть|покажи|показать|выведи|вывести|отобрази|отобразить)\b',low)) and re.search(r'\b(?:планировщик|мой день|окно (?:задач|расписания)|список (?:дел|задач)|задачи|расписание|планы|календарь)\b',low) and not re.search(r'\b(?:заметк\w*|обсидиан\w*|интернет\w*)\b',low):
        return 'window','завтра' if 'завтра' in low else 'вчера' if 'вчера' in low else 'сегодня'
    m=re.match(r'^(?:я\s+)?(?:выполнил[а]?|закончил[а]?|сделал[а]?|завершил[а]?|отметь|отметить|заверши|завершить|вычеркни)\s+(?:как выполненную\s+|выполненной\s+)?(?:задачу|дело|пункт)\s*(.*)$',low)
    if m:
        topic=re.sub(r'\s+(?:как выполненную|выполненной|выполнено)$','',m[1]).strip(' :,-')
        topic=re.sub(r'^(?:номер|под номером)\s+','',topic)
        return ('finish',topic) if topic else ('help','')
    if re.search(r'\b(?:задач\w*|дела|дел|планы|планов|расписани\w*)\b',low) and (re.match(r'^(?:какие|какое|что|сколько|расскажи|скажи|прочитай|озвучь|перечисли|напомни|расписание|задачи|планы)\b',low)) and not re.search(r'\b(?:через|добавить|записать|интернет|найти)\b',low) and (re.search(r'\b(?:мои|моих|моим|мне|у меня|сегодня|завтра|вчера|на день|расписание)\b',low) or low in ('задачи','дела','планы','какие задачи','какие дела','какие планы','озвучь задачи','прочитай задачи','перечисли задачи')):
        if low.startswith('напомни') and not re.search(r'\b(?:мои|мне мои|на сегодня|на завтра|расписание)\b',low):return exact_intent(low)
        day='завтра' if 'завтра' in low else 'вчера' if 'вчера' in low else 'сегодня'
        kind='events' if 'расписани' in low else 'tasks' if re.search(r'\b(?:задач\w*|дела|дел)\b',low) else 'overview_day'
        return kind,day
    if low in ('что у меня запланировано сегодня','что у меня запланировано на завтра','что мне сегодня делать','что мне делать завтра','что на сегодня','что на завтра','какие у меня планы'):
        return 'overview_day','завтра' if 'завтра' in low else 'сегодня'
    # Accept natural ordering of timer and reminder words, keeping original parser for old forms.
    low=re.sub(r'^(?:засеки|отсчитай)\s+','таймер на ',low)
    low=re.sub(r'^(?:поставь|установи|запусти|включи|создай)\s+(?:мне\s+)?таймер\s+(?:длительностью\s+)?','таймер ',low)
    low=re.sub(r'^таймер\s+(?=(?:\d|[а-я]+\s+(?:секунд|минут|час)))','таймер на ',low) if not low.startswith(('таймер на ','таймер через ')) else low
    low=re.sub(r'^напомни\s+мне\s+','напомни ',low)
    low=re.sub(r'^(?:поставь|установи|создай|добавь)\s+(?:мне\s+)?напоминание\s+','напомни ',low)
    low=re.sub(r'^напомни\s+на\s+','напомни ',low)
    low=re.sub(r'^(?:разбуди\s+меня|будильник)\s+в\s+','будильник на ',low)
    low=re.sub(r'^(?:поставь|установи)\s+(?:мне\s+)?будильник\s+в\s+','будильник на ',low)
    m=re.fullmatch(r'напомни\s+(.+?)\s+через\s+(.+?)\s+(секунд[уы]?|минут[уы]?|час(?:а|ов)?)',low)
    if m:return 'relative',('напомни',m[2],m[3],m[1])
    return exact_intent(low)

def answer(command):
    kind,arg=command
    if kind=='finish':return finish(root(),arg)
    if kind=='window':
        print('[Планировщик] Открыть окно: '+arg,flush=True);return 'Открываю планировщик.'
    if kind in ('overview','overview_day','tasks','events'):
        day=date.today()+timedelta(days=1 if arg=='завтра' else -1 if arg=='вчера' else 0)
        d=daily(root(),day); tasks=[x['text'] for x in d['tasks'] if not x['done']]; ev=[x['time']+' '+x['text'] for x in d['events']]
        prefix={'завтра':'На завтра: ','вчера':'На вчера: '}.get(arg,'На сегодня: ')
        parts=[]
        if kind!='events':parts.append('Задачи: '+ '; '.join(tasks[:10]) if tasks else 'Нет открытых задач.')
        if kind!='tasks':parts.append('Расписание: '+ '; '.join(ev[:10]) if ev else 'Нет событий расписания.')
        return prefix+'. '.join(x.rstrip('.') for x in parts)+'.'
    if kind=='relative':
        what,n,unit,title=arg; seconds=number(n)*(1 if unit.startswith('сек') else 60 if unit.startswith('мин') else 3600)
        if not 1<=seconds<=86400:raise ValueError('Укажи длительность от одной секунды до суток.')
        return add_alarm(datetime.now()+timedelta(seconds=seconds),title or ('Таймер' if what=='таймер' else 'Дело'),'timer' if what=='таймер' else 'reminder')
    if kind=='absolute':
        day,clock,title=arg; h,m=map(int,re.split('[:.]',clock));when=datetime.combine(date.today()+timedelta(days=day=='завтра'),datetime.min.time()).replace(hour=h,minute=m)
        return add_alarm(when,title)
    if kind=='alarm':
        h,m=map(int,re.split('[:.]',arg));now=datetime.now();when=now.replace(hour=h,minute=m,second=0,microsecond=0)
        if when<=now:when+=timedelta(days=1)
        return add_alarm(when,'Будильник')
    return 'Скажи: таймер на пять минут, напомни через десять минут проверить урок, будильник на семь ноль ноль, или выполнил задачу и её название.'
