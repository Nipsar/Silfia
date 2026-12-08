"""Bounded local, read-only Markdown vault access. No network or model calls."""
import os
import re
import stat
import time
from pathlib import Path
from datetime import date, timedelta
import interrupt_runtime as rt

MAX_FILES=10000
MAX_BYTES=256*1024
MAX_SCAN_BYTES=32*1024*1024
DEFAULT=Path.home()/'Desktop'/'второй мозг'

def norm(s):
    return ' '.join(re.findall(r'\w+',str(s).casefold().replace('ё','е')))

def linked(p):
    s=p.lstat()
    return stat.S_ISLNK(s.st_mode) or bool(getattr(s,'st_file_attributes',0)&0x400)

def root_for(value=None):
    p=Path(value or DEFAULT).expanduser()
    if not p.is_absolute() or not p.is_dir():raise ValueError('Папка Obsidian не найдена. Укажи путь во вкладке Obsidian.')
    if p==Path(p.anchor) or p.resolve()==Path.home().resolve():raise ValueError('Выбери именно папку хранилища, не весь диск или профиль.')
    return p.resolve()

def notes(root):
    root=root_for(root); count=0; visited=0; deadline=time.monotonic()+5
    for directory,dirs,files in os.walk(root,followlinks=False):
        rt.check(); visited+=1
        if visited>MAX_FILES or time.monotonic()>deadline:return
        allowed=[]
        for n in dirs:
            try:
                if not n.startswith('.') and n.casefold() not in ('trash','node_modules') and not linked(Path(directory)/n):allowed.append(n)
            except OSError:pass
        dirs[:]=sorted(allowed)
        for n in sorted(files):
            rt.check();count+=1
            if count>MAX_FILES or time.monotonic()>deadline:return
            p=Path(directory)/n
            try:
                if n.startswith('.') or p.suffix.lower()!='.md' or linked(p) or not p.is_file() or not p.resolve().is_relative_to(root):continue
                yield p
            except OSError:continue

def read(p,root):
    rt.check()
    try:
        if linked(p) or not p.resolve().is_relative_to(root) or p.stat().st_size>MAX_BYTES:return None
        with p.open('rb') as f:raw=f.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:return None
        return raw.decode('utf-8-sig')
    except (OSError,UnicodeError):return None

def clean(s):
    s=re.sub(r'!\[\[[^\]]*\]\]|!\[[^\]]*\]\([^)]*\)', '',s)
    s=re.sub(r'\[\[([^\]|]+)\|([^\]]+)\]\]',r'\2',s)
    s=re.sub(r'\[\[([^\]]+)\]\]',r'\1',s)
    s=re.sub(r'\[([^\]]+)\]\([^)]*\)',r'\1',s)
    s=re.sub(r'(?m)^\s*(?:#{1,6}\s+|[-*+]\s+\[[ xX]\]\s*|[-*+]\s+)','',s)
    return re.sub(r'\s+',' ',s.replace('**','').replace('`','')).strip()

def search(root,query,limit=12):
    root=root_for(root); q=norm(query); terms=q.split(); results=[]; total=0
    if not q or len(q)>240:raise ValueError('Укажи тему поиска до 240 символов.')
    for p in notes(root):
        rt.check(); title=norm(p.stem); title_hit=q in title or all(t in title for t in terms)
        text=read(p,root) if total<MAX_SCAN_BYTES else None
        if text is not None:total+=len(text.encode('utf-8'))
        body=norm(text or ''); body_hit=q in body or all(t in body for t in terms)
        if not title_hit and not body_hit:continue
        snippet=''
        if text:
            # Prefer actual content over a heading that merely repeats the filename.
            fallback=''
            for line in text.splitlines():
                rt.check()
                candidate=clean(line)
                if not candidate or norm(candidate)==title:continue
                if not fallback:fallback=candidate[:260]
                if any(t in norm(candidate) for t in terms):snippet=candidate[:260];break
            if not snippet and title_hit:snippet=fallback
        results.append({'title':p.stem,'path':str(p.relative_to(root)),'snippet':snippet,'score':(10 if title==q else 5 if title_hit else 1)})
    return sorted(results,key=lambda r:(-r['score'],r['path'].casefold()))[:limit]

def read_named(root,title):
    root=root_for(root); q=norm(title); matches=[]
    for p in notes(root):
        if norm(p.stem)==q:matches.append(p)
    if not matches:return 'Заметка с таким названием не найдена. Попробуй поиск по заметкам.'
    if len(matches)>1:return 'Есть несколько заметок с таким названием. Уточни название в Obsidian. '+ '; '.join(str(p.relative_to(root)) for p in matches[:5])
    text=read(matches[0],root)
    if text is None:return 'Не удалось прочитать заметку: она слишком большая или недоступна.'
    text=clean(text)
    return 'Заметка '+matches[0].stem+'. '+(text[:1600]+(' Продолжение в Obsidian.' if len(text)>1600 else '') if text else 'Заметка пуста.')

def selected_date(phrase,today=None):
    today=today or date.today(); s=str(phrase).casefold()
    m=re.search(r'\b(\d{4})\s*[-.]\s*(\d{1,2})\s*[-.]\s*(\d{1,2})\b',s)
    if m:return date(*map(int,m.groups()))
    m=re.search(r'\b(\d{1,2})[.]\s*(\d{1,2})[.](\d{4})\b',s)
    if m:
        d,mo,y=map(int,m.groups());return date(y,mo,d)
    if 'послезавтра' in s:return today+timedelta(days=2)
    if 'завтра' in s:return today+timedelta(days=1)
    if 'вчера' in s:return today-timedelta(days=1)
    return today

def daily(root,day):
    root=root_for(root); rows=[]; found=[]
    for p in notes(root):
        rt.check()
        try:
            if not re.fullmatch(r'\d{4}\s*-\s*\d{1,2}\s*-\s*\d{1,2}|\d{1,2}\.\d{1,2}\.\d{4}',p.stem):continue
            if selected_date(p.stem)!=day:continue
        except ValueError:continue
        found.append(str(p.relative_to(root)))
        text=read(p,root)
        if text is None:continue
        fenced=False
        for line in text.splitlines():
            if re.match(r'^\s*(?:```|~~~)',line):fenced=not fenced;continue
            if fenced:continue
            m=re.match(r'^\s*(?:[-*+]|\d+[.)])\s+\[([ xX])\]\s+(.+)',line)
            if m:rows.append({'type':'task','done':m[1]!=' ','text':clean(m[2])[:350],'path':found[-1]})
            elif re.match(r'^\s*(?:[-*+]\s+)?(?:[01]?\d|2[0-3]):[0-5]\d\b',line):rows.append({'type':'schedule','done':False,'text':clean(line)[:350],'path':found[-1]})
            if len(rows)>=100:break
        if len(rows)>=100:break
    return {'date':day.isoformat(),'files':found,'rows':rows}

# Explicit local scope takes precedence over any internet/search intent.
SCOPE = r'(?:в\s+(?:обсидиан(?:е|и)?|obsidian|заметк(?:ах|и)|(?:моих|личных)\s+заметках|втором\s+мозге)|по\s+(?:(?:моим|личным)\s+)?заметкам|по\s+обсидиан(?:у|е)?|по\s+obsidian)'
SEARCH_VERB = r'(?:найди|найти|поищи|поиск(?:ать)?|ищи|искать|отыщи|проведи\s+поиск|выполни\s+поиск|сделай\s+поиск|запусти\s+поиск|покажи|посмотри|проверь|что\s+(?:есть|у\s+меня)|есть\s+ли|что\s+я\s+записывал(?:а)?)'

def search_query(s):
    s=' '.join(s.split())
    # Strip command scaffolding, not content in the middle of a topic.
    old=None
    while s!=old:
        old=s
        s=re.sub(r'^(?:пожалуйста|мне|информацию|информация|записи|заметки|что-нибудь|что нибудь|о|об|про|на тему|по теме|по запросу)\b\s*','',s).strip()
    return re.sub(r'\s+пожалуйста$','',s).strip()

def intent(phrase):
    s=str(phrase).strip(); n=norm(s)
    n=re.sub(r'^(?:пожалуйста|можешь|можно|давай)\s+','',n)
    # A request to open the application, or a general question about Obsidian,
    # is not a request to read private notes. Explicit local scope is required.
    m=re.match(r'^(?:прочитай|прочти|озвучь|покажи содержимое)\s+(?:мне\s+)?заметку(?:\s+(.+))?$',n)
    if m:return 'read',m[1] or ''
    if re.fullmatch(r'(?:(?:какие|покажи|прочитай|назови|озвучь|что у меня)\s+)?(?:у меня\s+)?(?:мои\s+)?(?:задачи|дела|планы|расписание)(?:\s+(?:у меня|в обсидиане|в заметках))?(?:\s+(?:на\s+)?(?:сегодня|завтра|послезавтра|вчера|\d{4} \d{1,2} \d{1,2}|\d{1,2} \d{1,2} \d{4}))?',n):return ('schedule' if 'расписание' in n else 'tasks'),s
    if re.match(r'^'+SEARCH_VERB+r'\s+(?:в интернете|в сети|в гугле|в google|в bing|в duckduckgo)\b',n):return None
    if re.match(r'^(?:запомни|забудь|запиши|добавь|открой|закрой|запусти обсидиан)\b',n):return None
    m=re.match(r'^(?:найди|поищи|ищи|поиск)\s+(?:мне\s+)?заметк(?:у|и|ок)(?:\s+(.+))?$',n)
    if m:return 'search',search_query(m[1] or '')
    # Accept the scope before or after the topic, plus a standalone search mode.
    m=re.match(r'^'+SEARCH_VERB+r'\b\s*(.*?)\b'+SCOPE+r'\b\s*(.*)$',n)
    if not m:m=re.match(r'^'+SEARCH_VERB+r'\s+'+SCOPE+r'\b\s*(.*)$',n)
    if m:
        chunks=m.groups(); topic=search_query(' '.join(x for x in chunks if x).strip())
        return 'search',topic
    # Scope first: “в заметках найди Java”, “по заметкам поиск Java”.
    m=re.match(r'^'+SCOPE+r'\b\s*(.*)$',n)
    if m:
        tail=re.sub(r'^'+SEARCH_VERB+r'\b\s*','',m[1]);return 'search',search_query(tail)
    # If an explicit search-like request mentions local notes but is malformed,
    # ask locally instead of leaking a private query into web search.
    if re.match(r'^'+SEARCH_VERB+r'\b',n) and re.search(r'\b(?:заметкам|заметках|обсидиане|obsidian|втором мозге)\b',n) and not re.search(r'\b(?:в интернете|в сети|в гугле|в google|в bing|в duckduckgo)\b',n):
        return 'search',''
    return None

def answer(command,root=None):
    if os.environ.get('SYLPHIA_OBSIDIAN','1')!='1':return 'Доступ к заметкам отключён во вкладке Obsidian.'
    root=root_for(root or os.environ.get('SYLPHIA_VAULT') or DEFAULT); kind,arg=command
    if kind=='search':
        rows=search(root,arg)
        if not rows:return 'В проверенных заметках ничего не найдено. Попробуй другое ключевое слово.'
        parts=[r['title']+(': '+r['snippet'] if r['snippet'] and norm(r['snippet'])!=norm(r['title']) else '') for r in rows[:3]]
        return 'Нашла заметки: '+ '; '.join(parts)+ ('. Есть другие совпадения.' if len(rows)>3 else '.')
    if kind=='read':return read_named(root,arg)
    try:day=selected_date(arg)
    except ValueError:return 'Такой даты нет.'
    result=daily(root,day)
    if not result['files']:return 'Ежедневная заметка на эту дату не найдена.'
    rows=[r['text'] for r in result['rows'] if not r['done'] and (r['type']=='schedule' if kind=='schedule' else r['type']=='task')]
    if not rows:return 'В найденных заметках нет '+('строк расписания со временем.' if kind=='schedule' else 'незавершённых задач.')
    return ('Расписание: ' if kind=='schedule' else 'Незавершённые задачи: ')+ '; '.join(rows[:10])+ ('. Остальные записи во вкладке Obsidian.' if len(rows)>10 else '.')
