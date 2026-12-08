# -*- coding: utf-8 -*-
"""Local bilingual Silero synthesis; preserve the Russian speaker."""
from pathlib import Path
import re, wave, os, unicodedata
MODEL_URL='https://models.silero.ai/models/tts/ru/v5_ru.pt'
EN_URL='https://models.silero.ai/models/tts/en/v3_en.pt'
SPEAKERS=('baya','kseniya','xenia')
RATE=24000
_models={}
RU_ONES='ноль один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать'.split()
EN_ONES='zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split()
RU_TENS='- - двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто'.split()
EN_TENS='- - twenty thirty forty fifty sixty seventy eighty ninety'.split()
RU_HUND='- сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот'.split()
RU_GROUPS=[('',)*3,('тысяча','тысячи','тысяч'),('миллион','миллиона','миллионов'),('миллиард','миллиарда','миллиардов'),('триллион','триллиона','триллионов'),('квадриллион','квадриллиона','квадриллионов')]
EN_GROUPS=['','thousand','million','billion','trillion','quadrillion']

def integer(s,lang):
    ones=RU_ONES if lang=='ru' else EN_ONES
    if len(s)>18 or (len(s)>1 and s.startswith('0')):return ' '.join(ones[int(x)] for x in s)
    n=int(s)
    if not n:return ones[0]
    groups=[];i=0
    while n:
        n,g=divmod(n,1000)
        if g:
            out=[];h,t=divmod(g,100)
            if h:out.extend([RU_HUND[h]] if lang=='ru' else [ones[h],'hundred'])
            if t>=20:out.append((RU_TENS if lang=='ru' else EN_TENS)[t//10]);t%=10
            if t:out.append(('одна' if t==1 else 'две') if lang=='ru' and i==1 and t in (1,2) else ones[t])
            if i:
                if lang=='ru':out.append(RU_GROUPS[i][0 if g%10==1 and g%100!=11 else 1 if g%10 in (2,3,4) and not 12<=g%100<=14 else 2])
                else:out.append(EN_GROUPS[i])
            groups.insert(0,' '.join(out))
        i+=1
    return ' '.join(groups)

def number(s,lang):
    s=s.replace('−','-');prefix=''
    if s[0] in '+-':
        prefix=({'-':'минус ','+':'плюс '} if lang=='ru' else {'-':'minus ','+':'plus '})[s[0]];s=s[1:]
    # Thousands grouping by spaces, and English grouping by commas.
    s=s.replace(' ','').replace('\u00a0','').replace('\u202f','')
    if lang=='en' and re.fullmatch(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?',s):s=s.replace(',','')
    parts=re.split('[.,]',s)
    if len(parts)==1:return prefix+integer(s,lang)
    sep=(' запятая ' if ',' in s and '.' not in s else ' точка ') if lang=='ru' else ' point '
    if len(parts)>2:return prefix+sep.join(integer(x,lang) for x in parts)
    # Read each fractional digit, preserving precision and leading zeroes.
    return prefix+integer(parts[0],lang)+sep+' '.join((RU_ONES if lang=='ru' else EN_ONES)[int(x)] for x in parts[1])

LATIN=re.compile(r'[A-Za-z]');CYR=re.compile(r'[А-Яа-яЁё]')
TOKEN=re.compile(r"[A-Za-z]+(?:['’\-][A-Za-z]+)*|[А-Яа-яЁё]+|[+−-]?\d+(?:[ \u00a0\u202f]\d{3}(?!\d))*(?:[.,]\d+)*|[^\w\s]|\S",re.UNICODE)
LETTER_NAMES=dict(zip('abcdefghijklmnopqrstuvwxyz','эй би си ди и эф джи эйч ай джей кей эл эм эн оу пи кью ар эс ти ю ви даблъю экс уай зи'.split()))
BRANDS={'hello':'хэллоу','world':'уорлд','good':'гуд','morning':'морнинг','thank':'сэнк','you':'ю','gemini':'джемини','python':'пайтон','java':'джава','whisper':'уиспер','groq':'грок','chatgpt':'чат джи пи ти','youtube':'ютуб','windows':'виндоус','github':'гитхаб','roblox':'роблокс','obsidian':'обсидиан','open':'оупен','ai':'эй ай'}

def prepare(text):
    """Return language runs; numbers are spoken, source text remains untouched."""
    s=unicodedata.normalize('NFKC',str(text or '')).replace('’',"'")
    s=re.sub(r'https?://[^\s<>]+',' ссылка в журнале ',s)
    s=re.sub(r'```.*?```',' пример кода в журнале ',s,flags=re.S)
    s=re.sub(r'!?(?:\[([^\]]+)\])\([^\n)]*\)',r'\1',s)
    s=re.sub(r'\[\d+(?:[, -]\d+)*\]','',s)
    s=s.replace('**','').replace('__','').replace('`','').replace('~~','')
    s=re.sub(r'(?m)^\s*(?:>+\s*)+', '',s)
    s=re.sub(r'(?m)^\s*[-=_*]{3,}\s*$', '',s)
    s=re.sub(r'(?m)^[ \t]*\|?[ \t]*:?-{3,}:?(?:[ \t]*\|[ \t]*:?-{3,}:?)+[ \t]*\|?[ \t]*$', '',s)
    s=s.replace('|',',')
    s=re.sub(r'(?<=\d)\s*°\s*[CСcс]\b',' градусов Цельсия',s)
    s=re.sub(r'(?m)^\s*[-*•#]+\s+','',s)
    # ISO dates are dates, not subtraction. Read components in order.
    s=re.sub(r'(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)',r'\1.\2.\3',s)
    # Space around binary operations so signs are not swallowed.
    s=re.sub(r'(?<=\d)\s*([+−\-*/×÷=<>≤≥])\s*(?=\d)',r' \1 ',s)
    ts=TOKEN.findall(s); langs=['en' if LATIN.search(x) else 'ru' if CYR.search(x) else '' for x in ts]
    first=next((x for x in langs if x),'ru'); previous=first; runs=[]
    operators={'ru':{'+':'плюс','-':'минус','−':'минус','*':'умножить на','×':'умножить на','/':'разделить на','÷':'разделить на','=':'равно','%':'процентов','₽':'рублей','$':'долларов','€':'евро','°':'градусов','<':'меньше','>':'больше','≤':'меньше или равно','≥':'больше или равно'},'en':{'+':'plus','-':'minus','−':'minus','*':'times','×':'times','/':'divided by','÷':'divided by','=':'equals','%':'percent','$':'dollars','€':'euros','°':'degrees','<':'less than','>':'greater than','≤':'less than or equal to','≥':'greater than or equal to','₽':'rubles'}}
    for i,(t,l) in enumerate(zip(ts,langs)):
        lang=l or previous
        if l:previous=l
        if re.fullmatch(r'[+−-]?\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)*',t):v=number(t,lang)
        elif t in operators[lang]:
            if t in ('+','-','−','*','/','×','÷','=','<','>','≤','≥') and not (i>0 and i+1<len(ts) and re.search(r'\d$',ts[i-1]) and re.match(r'\d',ts[i+1])):continue
            v=operators[lang][t]
        elif l:
            acronyms={'API':'A P I','GPT':'G P T','HTML':'H T M L','CSS':'C S S','SQL':'S Q L','CPU':'C P U','GPU':'G P U','URL':'U R L','VPN':'V P N','AI':'A I','ChatGPT':'Chat G P T','HTTP':'H T T P','HTTPS':'H T T P S','JSON':'J son','USB':'U S B','RAM':'ram'}
            v=acronyms.get(t,t) if lang=='en' else t
        elif t in '.,!?;:':
            if runs:runs[-1][1]+=(t if not runs[-1][1].endswith(t) else '')
            continue
        else:continue
        if runs and runs[-1][0]==lang:runs[-1][1]+=' '+v
        else:runs.append([lang,v])
    return [(l,t) for l,t in runs if t.strip()]

def fallback_en(text):
    return re.sub(r'[A-Za-z]+',lambda m:BRANDS.get(m[0].lower(),' '.join(LETTER_NAMES[x] for x in m[0].lower())),text)

def model_path(project):return Path(project)/'models'/'sylphia-silero'/'v5_ru.pt'
def english_path(project):return model_path(project).with_name('v3_en.pt')
def load_model(project,lang='ru'):
    path=model_path(project) if lang=='ru' else english_path(project)
    if path not in _models:
        import torch
        torch.set_num_threads(min(4,os.cpu_count() or 1))
        if not path.is_file():raise FileNotFoundError('Silero не установлен: '+str(path))
        model=torch.package.PackageImporter(str(path)).load_pickle('tts_models','model');model.to(torch.device('cpu'));_models[path]=model
        print('[Silero] Модель '+lang+' загружена на CPU.',flush=True)
    return _models[path]

def chunks(text,limit=350):
    text=' '.join(str(text).split())
    while len(text)>limit:
        cut=max(text.rfind(c,0,limit+1) for c in '.!?;')+1
        if cut<limit//3:cut=text.rfind(' ',0,limit+1)
        if cut<=0:cut=limit
        yield text[:cut].strip();text=text[cut:].strip()
    if text:yield text

def synthesize(project,text,speaker,destination):
    if speaker not in SPEAKERS:raise ValueError('Неизвестный голос')
    import numpy as np
    import torch
    runs=prepare(text) or [('ru','Ответ есть в журнале.')]; index=0
    with wave.open(str(destination),'wb') as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(RATE)
        for lang,part in runs:
            voice=speaker
            if lang=='en':
                if english_path(project).is_file():
                    voice=os.environ.get('SYLPHIA_EN_VOICE','en_0')
                    if not re.fullmatch(r'en_(?:[0-9]|[1-9][0-9]|10[0-9]|11[0-7])',voice):voice='en_0'
                else:lang='ru';part=fallback_en(part);print('[Silero] Английская модель не установлена; используется произношение русскими буквами.',flush=True)
            model=load_model(project,lang)
            for segment in chunks(part):
                with torch.inference_mode():audio=model.apply_tts(text=segment,speaker=voice,sample_rate=RATE)
                samples=audio.detach().cpu().numpy().reshape(-1)
                if not samples.size or not np.isfinite(samples).all():raise ValueError('Silero вернул некорректный звук')
                if index:wav.writeframes(b'\0'*(RATE//24*2))
                wav.writeframes((np.clip(samples,-1,1)*32767).astype('<i2').tobytes());index+=1
