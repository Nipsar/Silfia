"""Local desktop bridge, using existing Sylphia 0.4 installation and settings."""
import ast, os, sys, json, time, re, subprocess, threading, shutil, webbrowser, uuid
from pathlib import Path
from datetime import datetime
from collections import deque
from urllib.parse import urlsplit
BASE=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(BASE))
import sylphia as legacy
from secure_key import load_key, save_key, delete_key
from speech_patch import ensure_voice_patch
from memory_store import Memory
import obsidian_tools as obsidian
import obsidian_search as native_search
import planner
import owner_voice as owner_voice
from datetime import date
WEB=Path(__file__).resolve().parent/'web'
STATES=['Idle','Listening','Thinking','Speaking','Happy','Confused','Sleep','WakeUp','Error']
LABELS=dict(zip(STATES,['Ожидаю команду','Слушаю','Думаю','Говорю','Радуюсь','Не поняла','Сплю','Просыпаюсь','Ошибка']))

def literals(path):
    tree=ast.parse(path.read_text(encoding='utf-8-sig'))
    result={}
    for node in tree.body:
        if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name) and node.targets[0].id in ('APPS','SITES','CUSTOM_PATHS'):
            result[node.targets[0].id]=(node,ast.literal_eval(node.value))
    return result

def change_literals(path,changes):
    import pprint
    source=path.read_text(encoding='utf-8-sig'); lines=source.splitlines(keepends=True)
    entries=literals(path)
    for name in sorted(changes,key=lambda x: entries[x][0].lineno,reverse=True):
        node=entries[name][0]
        lines[node.lineno-1:node.end_lineno]=[name+' = '+pprint.pformat(changes[name],sort_dicts=False,width=100)+'\n']
    updated=''.join(lines); compile(updated,str(path),'exec')
    backup=path.with_name(path.name+'.before-050.bak')
    if not backup.exists(): shutil.copy2(path,backup)
    tmp=path.with_name(path.name+'.050.tmp'); tmp.write_text(updated,encoding='utf-8'); os.replace(tmp,path)

class Controller:
    def __init__(self):
        self.lock=threading.RLock(); self.config=legacy.load_settings(); self.project=Path(self.config.get('project',str(legacy.DEFAULT))); self.engine=self.config.get('engine',legacy.GROQ_ENGINE); self.voice=self.config.get('voice','Бая · Silero')
        if self.engine not in legacy.ENGINES:self.engine=legacy.GROQ_ENGINE
        if self.voice not in legacy.VOICES:self.voice='Бая · Silero'
        self.smart_mode=bool(self.config.get('smart_mode',True)); self.name_free=bool(self.config.get('name_free',True)); self.memory=Memory(); self.internet=bool(self.config.get("internet",True)); self.search=bool(self.config.get("search",True)); self.search_model=str(self.config.get("search_model","ddgs"))
        if not self.config.get('search_081_migrated'):self.search_model='ddgs'
        self.en_voice=str(self.config.get('en_voice','en_0'))
        if not re.fullmatch(r'en_(?:[0-9]|[1-9][0-9]|10[0-9]|11[0-7])',self.en_voice):self.en_voice='en_0'
        self.vault=str(self.config.get("vault",obsidian.DEFAULT)); self.obsidian_on=bool(self.config.get("obsidian_on",True))
        self.vision=bool(self.config.get("vision",False)); self.fast_stt=bool(self.config.get("fast_stt",True)); self.interrupt_file=None
        try:self.end_pause=float(self.config.get('end_pause',1.5))
        except (TypeError,ValueError):self.end_pause=1.5
        if not 0.9<=self.end_pause<=2.5:self.end_pause=1.5
        self.key=''; self.key_error=False
        try:self.key=load_key(legacy.KEY_FILE)
        except Exception:self.key_error=True
        self.proc=None; self.job=None; self.stopping=False; self.state='Sleep'; self.until=0; self.speaking=0; self.processing=False; self.status='Остановлена'; self.last=''; self.logs=deque(maxlen=1000); self.seq=0; self.dialog=deque(maxlen=150); self.window=None; self.tray=None; self.exiting=False; self.preview='Автоматически'
        self.last_reminder=''
        self.planner_window=None;self.planner_lock=threading.Lock()
        try:self.vad_mode=int(self.config.get('vad_mode',2))
        except (ValueError,TypeError):self.vad_mode=2
        if self.vad_mode not in (1,2,3):self.vad_mode=2
        self.owner_on=bool(self.config.get('owner_on',False)); self.owner_device=str(self.config.get('owner_device','default'))
        try:self.owner_threshold=owner_voice.threshold(self.config.get('owner_threshold',.60))
        except (TypeError,ValueError):self.owner_threshold=.60
        self.owner_job=False;self.owner_status='';self.asleep=False
        self._log('Сильфия 0.9.4.1 готова. Запись голоса с диагностикой микрофона.')
    def _log(self,line):
        s=str(line).strip(); s=re.sub(r'\b(?:gsk_|AIza)[A-Za-z0-9_-]{12,}', '[ключ скрыт]',s)
        if self.key:s=s.replace(self.key,'[ключ скрыт]')
        if s:self.seq+=1; self.logs.append({'id':self.seq,'text':s})
    def _save(self):
        self.config.update(project=str(self.project),engine=self.engine,voice=self.voice,smart_mode=self.smart_mode,name_free=self.name_free,internet=self.internet,search=self.search,search_model=self.search_model,search_081_migrated=True,en_voice=self.en_voice,fast_stt=self.fast_stt,end_pause=self.end_pause,vad_mode=self.vad_mode,vision=self.vision,vault=self.vault,obsidian_on=self.obsidian_on,owner_on=self.owner_on,owner_threshold=self.owner_threshold,owner_device=self.owner_device); legacy.write_json(legacy.SETTINGS,self.config)
    def _busy(self):
        if self.proc is not None or self.job is not None:raise ValueError('Сначала остановите помощника или дождитесь завершения операции.')
    def _anim(self,s,hold=0):self.state=s; self.until=time.monotonic()+hold if hold else 0
    def _event(self,n):
        if n=='sleep':
            self.asleep=True;self.processing=False;self.speaking=0;self.status='Сплю · скажите «проснись»';self._anim('Sleep');return
        if n=='awake':
            self.asleep=False;self.status='Активна';self._anim('WakeUp',2.4);return
        if self.asleep and n in ('done','interrupted','listening','recognizing'):return
        if n=='cancelling':
            self.processing=False; self.speaking=0; self.status='Прерываю…'; self._anim('Thinking')
        elif n=='interrupted':
            self.processing=False; self.speaking=0; self.status='Активна'; self._anim('Idle'); self._log('[Стоп] Ответ прерван.')
        elif n=='listening':self._anim('Listening')
        elif n=='recognizing':self._anim('Thinking',40)
        elif n=='processing':self.processing=True; self._anim('Thinking')
        elif n=='speaking':self.speaking+=1; self._anim('Speaking')
        elif n=='spoken':
            self.speaking=max(0,self.speaking-1)
            if not self.speaking and self.state!='Error':self._anim('Thinking' if self.processing else 'Idle')
        elif n in ('done','happy','confused'):
            self.processing=False
            if not self.speaking and self.state!='Error':self._anim({'done':'Idle','happy':'Happy','confused':'Confused'}[n],0 if n=='done' else 3)
        elif n=='error':self._anim('Error',3)
    def _line(self,s):
        s=s.strip(); low=s.casefold()
        if s.startswith('[SYLPHIA_AVATAR] '):
            if not self.stopping:self._event(s.split()[-1])
            return
        self._log(s)
        if s in ('[Планировщик] Открыть окно: сегодня','[Планировщик] Открыть окно: завтра','[Планировщик] Открыть окно: вчера') and not self.stopping:
            threading.Thread(target=self.open_planner,args=(s.rsplit(' ',1)[-1],),daemon=True).start()
        if s.startswith('[Планировщик] Напоминание: '):
            self.last_reminder=s.split(': ',1)[1]
            if self.tray:
                def notify(tray,msg):
                    try:tray.notify(msg,'Сильфия')
                    except Exception:pass
                threading.Thread(target=notify,args=(self.tray,self.last_reminder),daemon=True).start()
        if self.stopping:return
        if 'started! please speak' in low:self.status='Активна'; self._anim('Idle')
        if low.startswith('[groq] распознаю'):self._event('recognizing')
        if low.startswith('[groq] error:') or ('[ирина ai]' in low and ('ошибка' in low or 'http 503' in low)):self._anim('Error',3)
        if low.startswith('[groq] распознано:') or low.startswith('input:') or 'input (cmd' in low or low.startswith('input (in context):'):
            self.last=s.split(':',1)[-1].strip(); self.status='Активна'
            if 'input (cmd' in low or low.startswith('input (in context):'):self.dialog.append({'role':'user','text':self.last,'time':datetime.now().strftime('%H:%M')})
            if low.startswith('[groq] распознано:') and not self.processing and not self.speaking:self._anim('Idle')
        if '[ирина ai] ответ:' in low or '[сильфия ai] ответ:' in low:self.dialog.append({'role':'assistant','text':s.split(':',1)[-1].strip(),'time':datetime.now().strftime('%H:%M')})
    def _reader(self,p,job=False):
        try:
            for line in p.stdout:
                with self.lock:
                    if job:
                        self._log(line)
                        if self.owner_job:self.owner_status=line.strip()
                    else:self._line(line)
        finally:
            p.stdout.close(); code=p.wait()
            with self.lock:
                if job:
                    self.job=None
                    if self.owner_job:self.owner_status+=(' · Готово' if code==0 else ' · Операция не завершена')
                    self.owner_job=False;self._log('[Операция] Код завершения: '+str(code))
                else:
                    expected=self.stopping; self.proc=None;self.asleep=False;
                    if self.interrupt_file:
                        try:self.interrupt_file.unlink(missing_ok=True)
                        except OSError:pass
                        self.interrupt_file=None
                    self.stopping=False; self.processing=False; self.speaking=0; self.status='Остановлена' if expected or code==0 else 'Ошибка запуска'; self._anim('Sleep' if expected or code==0 else 'Error'); self._log('Процесс завершён: '+str(code))
    def _spawn(self,args,env):
        return subprocess.Popen(args,cwd=str(self.project),env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    def snapshot(self,after=0):
        with self.lock:
            if self.until and time.monotonic()>=self.until:self._anim('Idle' if self.proc and not self.stopping else 'Sleep')
            return dict(owner_job=self.owner_job,owner_status=self.owner_status,owner_model=owner_voice.model_ready(),owner_profile=owner_voice.PROFILE.is_file(),last_reminder=self.last_reminder,running=self.proc is not None, busy=self.job is not None,stopping=self.stopping,state=self.state,state_label=LABELS[self.state],status=self.status,last=self.last,logs=[x for x in self.logs if x['id']>after],seq=self.seq,dialog=list(self.dialog),engine=self.engine,voice=self.voice,preview=self.preview,key_saved=bool(self.key),key_error=self.key_error,model_ready=(self.project/'models/sylphia-silero/v5_ru.pt').is_file(),english_ready=(self.project/'models/sylphia-silero/v3_en.pt').is_file())
    def configuration(self):
        with self.lock:
            core={}; ai={}; apps={}; sites={}; paths={}; error=''
            try:core=legacy.read_json(self.project/'options/core.json')
            except Exception as e:error=str(e)
            try:ai=legacy.read_json(self.project/'options/plugin_boltalka_vsegpt.json')
            except Exception:pass
            try:
                v=literals(self.project/'plugins/plugin_app_control.py'); apps=v['APPS'][1]; sites=v['SITES'][1]; paths=v['CUSTOM_PATHS'][1]
            except Exception:pass
            try: owner_devices=owner_voice.input_devices()
            except Exception: owner_devices=[]
            return dict(project=str(self.project),engines=list(legacy.ENGINES),voices=list(legacy.VOICES),names=core.get('voiceAssNames',''),engine=self.engine,voice=self.voice,key_saved=bool(self.key),gemini_key=bool(ai.get('apiKey')),model=ai.get('model',''),system=ai.get('system',''),endpoint=ai.get('apiBaseUrl',''),apps=[{'name':n,'path':paths.get(n,'')} for n in apps],sites=sites,error=error,autostart=self._autostart_status(),smart_mode=self.smart_mode,name_free=self.name_free,internet=self.internet,search=self.search,search_model=self.search_model,en_voice=self.en_voice,fast_stt=self.fast_stt,end_pause=self.end_pause,vad_mode=self.vad_mode,vision=self.vision,vault=self.vault,obsidian_on=self.obsidian_on,owner_on=self.owner_on,owner_threshold=self.owner_threshold,owner_device=self.owner_device,owner_devices=owner_devices)
    def preferences(self,engine,voice,names):
        with self.lock:
            self._busy()
            if engine not in legacy.ENGINES or voice not in legacy.VOICES:raise ValueError('Неизвестный движок или голос.')
            names='|'.join(dict.fromkeys(x.strip().casefold() for x in str(names).split('|') if x.strip()))
            if not names or len(names)>300 or not re.fullmatch(r'[а-яёa-z| -]+',names):raise ValueError('Укажите имена через |.')
            path=self.project/'options/core.json'; data=legacy.read_json(path)
            if 'voiceAssNames' not in data:raise ValueError('Нет voiceAssNames в core.json')
            if data['voiceAssNames']!=names:
                backup=path.with_name('core.before-050.json.bak')
                if not backup.exists():shutil.copy2(path,backup)
                data['voiceAssNames']=names; legacy.write_json(path,data)
            self.engine=engine; self.voice=voice; self._save(); return 'Настройки сохранены.'
    def set_smart_mode(self,enabled):
        with self.lock:
            self._busy(); self.smart_mode=bool(enabled); self._save(); return 'Режим сохранён. Применится при запуске.'
    def set_name_free(self,enabled):
        with self.lock:
            self._busy(); self.name_free=bool(enabled); self._save(); return 'Режим активации сохранён. Применится при запуске.'
    def set_fast_stt(self,enabled):
        with self.lock:
            self._busy(); self.fast_stt=bool(enabled); self._save(); return "Скорость распознавания сохранена."
    def set_end_pause(self,value):
        with self.lock:
            self._busy(); value=float(value)
            if not 0.9<=value<=2.5:raise ValueError('Пауза должна быть от 0,9 до 2,5 секунды.')
            self.end_pause=value;self._save();return 'Пауза сохранена.'
    def set_obsidian(self,enabled,vault):
        with self.lock:
            self._busy(); value=str(vault).strip()
            if enabled:value=str(obsidian.root_for(value))
            self.vault=value; self.obsidian_on=bool(enabled); self._save()
            return 'Настройки Obsidian сохранены.'
    def obsidian_search(self,query):
        with self.lock:
            if not self.obsidian_on:raise ValueError('Доступ к заметкам отключён.')
            root=self.vault
        return native_search.open_search(root,query)
    def obsidian_daily(self,day):
        with self.lock:
            if not self.obsidian_on:raise ValueError('Доступ к заметкам отключён.')
            root=self.vault
        if day not in ('сегодня','завтра','вчера'):raise ValueError('Выбери дату из списка.')
        return obsidian.daily(root,obsidian.selected_date(day))
    def set_vad_mode(self,value):
        with self.lock:
            self._busy();mode=int(value)
            if mode not in (1,2,3):raise ValueError('Неизвестный режим фильтрации.')
            self.vad_mode=mode;self._save();return 'Фильтр сохранён.'
    def open_planner(self,day='сегодня'):
        import webview
        from datetime import timedelta
        if day not in ('сегодня','завтра','вчера'):raise ValueError('Неверная дата.')
        value=(date.today()+timedelta(days=1 if day=='завтра' else -1 if day=='вчера' else 0)).isoformat()
        with self.planner_lock:
            if self.exiting:return 'Приложение закрывается.'
            w=self.planner_window
            if w is not None:
                try:
                    w.show();w.restore();w.evaluate_js('window.selectDay && window.selectDay('+json.dumps(value)+')');return 'Планировщик открыт.'
                except Exception:self.planner_window=None
            w=webview.create_window('Сильфия · Мой день',str(WEB/'planner.html'),js_api=PlannerAPI(self,value),width=1000,height=760,min_size=(680,500))
            self.planner_window=w
            def closed():
                if self.planner_window is w:self.planner_window=None
            w.events.closed+=closed
        return 'Планировщик открыт.'
    def planner_data(self,day):
        day=date.fromisoformat(str(day)); data={'date':day.isoformat(),'files':[],'tasks':[],'events':[],'error':''}
        with self.lock: enabled=self.obsidian_on; root=self.vault
        if enabled:
            try:data.update(planner.daily(root,day))
            except (OSError,ValueError) as e:data['error']=str(e)
        else:data['error']='Доступ к заметкам отключён.'
        data['alarms']=planner.alarms();return data
    def planner_task(self,row,done):
        with self.lock:
            if not self.obsidian_on:raise ValueError('Доступ к заметкам отключён.')
            return planner.set_task(self.vault,row,done)
    def planner_template(self):
        from urllib.parse import urlencode,quote
        with self.lock:
            if not self.obsidian_on:raise ValueError('Доступ к заметкам отключён.')
            p=planner.create_template(self.vault);root=obsidian.root_for(self.vault)
            os.startfile('obsidian://open?'+urlencode({'vault':native_search.vault_id(root),'file':p.name},quote_via=quote))
        return 'Расписание открыто в Obsidian. Заполни нужные дни.'
    def planner_alarm(self,when,text):return planner.add_alarm(datetime.fromisoformat(str(when)),text)
    def planner_delete_alarm(self,i):return planner.delete_alarm(i)
    def set_vision(self,enabled):
        with self.lock:
            self._busy(); self.vision=bool(enabled); self._save(); return 'Настройки зрения сохранены. Применятся при запуске.'
    def set_internet(self,enabled,search,model):
        with self.lock:
            self._busy();model=str(model).strip()
            if model!='ddgs' and not re.fullmatch(r'gemini-[a-zA-Z0-9.-]{1,100}',model):raise ValueError('Проверь идентификатор модели поиска.')
            self.internet=bool(enabled);self.search=bool(search);self.search_model=model;self._save();return 'Настройки интернета сохранены. Применятся при запуске.'
    def store_key(self,key,consent):
        with self.lock:
            self._busy(); key=str(key).strip()
            if not consent:raise ValueError('Подтвердите отправку аудио в Groq.')
            if not key.startswith('gsk_') or len(key)<20 or any(c.isspace() for c in key):raise ValueError('Нужен ключ Groq, начинающийся с gsk_.')
            save_key(legacy.KEY_FILE,key); self.key=key; self.key_error=False; return 'Ключ сохранён в DPAPI.'
    def remove_key(self):
        with self.lock:self._busy(); delete_key(legacy.KEY_FILE); self.key=''; self.key_error=False; return 'Ключ удалён.'
    def save_ai(self,model,system):
        with self.lock:
            self._busy(); model=str(model).strip(); system=str(system).strip()
            if not model or len(model)>200 or len(system)>15000:raise ValueError('Проверьте модель и системную инструкцию.')
            path=self.project/'options/plugin_boltalka_vsegpt.json'; data=legacy.read_json(path); backup=path.with_name(path.name+'.before-050.bak')
            if not backup.exists():shutil.copy2(path,backup)
            if data.get('model_spravka')==data.get('model'):data['model_spravka']=model
            data['model']=model; data['system']=system; legacy.write_json(path,data); return 'Настройки Gemini сохранены. Ключ не изменён.'
    def save_targets(self,paths,sites):
        with self.lock:
            self._busy(); path=self.project/'plugins/plugin_app_control.py'; values=literals(path); old=values['CUSTOM_PATHS'][1].copy(); apps=values['APPS'][1]
            for name,value in paths.items():
                if name not in apps:raise ValueError('Неизвестное приложение.')
                value=str(value).strip()
                if value and not value.casefold().endswith(('.exe','.lnk')):raise ValueError('Нужен путь к EXE или LNK.')
                old[name]=value
            clean={}
            for name,url in sites.items():
                name=' '.join(str(name).casefold().split()); url=str(url).strip(); parsed=urlsplit(url)
                if not name or name in apps or len(name)>80 or parsed.scheme not in ('https','http') or not parsed.hostname or parsed.username or parsed.password:raise ValueError('Проверьте название и HTTP(S)-адрес сайта.')
                clean[name]=url
            change_literals(path,{'CUSTOM_PATHS':old,'SITES':clean}); return 'Список сохранён. Новые сайты доступны голосом после запуска.'
    def start(self,consent):
        with self.lock:
            self._busy(); py=legacy.python_for(self.project); cloud=self.engine==legacy.GROQ_ENGINE; script=(BASE if cloud else self.project)/legacy.ENGINES[self.engine]
            if not py.is_file() or not script.is_file():raise ValueError('Не найден Python или распознаватель: '+str(script))
            env=legacy.child_env(py); env.pop('SYLPHIA_GROQ_KEY',None); env['SYLPHIA_SMART_MODE']='1' if self.smart_mode else '0'; env['SYLPHIA_NAME_FREE']='1' if self.name_free else '0'; env['SYLPHIA_INTERNET']='1' if self.internet else '0'; env['SYLPHIA_SEARCH']='1' if self.search else '0'; env['SYLPHIA_SEARCH_MODEL']=self.search_model; env['SYLPHIA_EN_VOICE']=self.en_voice; env['SYLPHIA_BILINGUAL_TTS']='1' if legacy.VOICES[self.voice] else '0'
            env['SYLPHIA_VAULT']=self.vault; env['SYLPHIA_OBSIDIAN']='1' if self.obsidian_on else '0'
            env['SYLPHIA_VISION']='1' if self.vision else '0'
            if self.owner_on and not cloud:raise ValueError('Проверка владельца доступна только с Whisper/Groq. Отключите её или выберите Whisper.')
            if cloud:
                if self.owner_on and not (owner_voice.model_ready() and owner_voice.PROFILE.is_file()):raise ValueError('Сначала установите модель и запишите профиль владельца.')
                env['SYLPHIA_OWNER']='1' if self.owner_on else '0';env['SYLPHIA_OWNER_THRESHOLD']=str(self.owner_threshold)
                if not consent or not self.key:raise ValueError('Сохраните Groq API-ключ и подтвердите отправку аудио.')
                env['SYLPHIA_GROQ_KEY']=self.key
                env['SYLPHIA_FAST_STT']='1' if self.fast_stt else '0'
                env['SYLPHIA_END_PAUSE']=str(self.end_pause)
                env['SYLPHIA_VAD_MODE']=str(self.vad_mode)
                self.interrupt_file=BASE/('interrupt-'+uuid.uuid4().hex+'.signal')
                env['SYLPHIA_INTERRUPT_FILE']=str(self.interrupt_file)
            try:
                result=ensure_voice_patch(self.project)
                if result:self._log(result)
            except Exception as e:self._log('Очистка озвучки: '+str(e))
            legacy.set_tts(self.project,legacy.VOICES[self.voice]);
            if legacy.VOICES[self.voice]:
                path=self.project/'options/core.json';data=legacy.read_json(path)
                for k in ('ttsEngineId','ttsEngineId2'):
                    if str(data.get(k,'')).startswith('sylphia_silero_'):data[k]+='_v081_'+self.en_voice
                legacy.write_json(path,data)
            self._save(); self.proc=self._spawn([str(py),'-u',str(Path(__file__).parent/'smart_bridge.py'),str(script)],env)
            self.stopping=False; self.processing=False; self.speaking=0; self.preview='Автоматически'; self.status='Запускается'; self.last=''; self._anim('WakeUp',2.4); self._log('Запуск '+script.name); threading.Thread(target=self._reader,args=(self.proc,),daemon=True).start(); return 'Помощник запускается.'
    def interrupt(self):
        with self.lock:
            if not self.proc or self.stopping or not self.interrupt_file:raise ValueError("Прерывание доступно при запущенном Whisper/Groq.")
            self.interrupt_file.touch(); return "Прерываю текущую операцию."
    def stop(self):
        with self.lock:
            if self.proc and not self.stopping:
                self.stopping=True; self.status='Остановка'; self._anim('Sleep'); self.proc.terminate()
            return 'Остановка запрошена.'
    def owner_settings(self,enabled,limit):
        with self.lock:
            self._busy(); limit=owner_voice.threshold(limit)
            if enabled and not (owner_voice.model_ready() and owner_voice.PROFILE.is_file()):raise ValueError('Сначала установите модель и запишите профиль.')
            self.owner_on=bool(enabled);self.owner_threshold=limit;self._save();return 'Проверка владельца сохранена.'
    def owner_set_device(self,device):
        with self.lock:
            self._busy(); device=str(device or 'default')
            if device!='default':
                try:index=int(device)
                except ValueError:raise ValueError('Выберите доступный микрофон.')
                if not any(d['index']==index for d in owner_voice.input_devices()):raise ValueError('Выбранный микрофон недоступен.')
                device=str(index)
            self.owner_device=device;self._save()
            label='микрофон Windows по умолчанию' if device=='default' else next(d['name'] for d in owner_voice.input_devices() if d['index']==int(device))
            return 'Выбран: '+label
    def owner_action(self,action):
        with self.lock:
            self._busy()
            if action=='delete':
                owner_voice.PROFILE.unlink(missing_ok=True);self.owner_on=False;self._save();self.owner_status='Профиль удалён';return self.owner_status
            if action not in ('install','enroll','test'):raise ValueError('Неизвестная операция')
            if action=='enroll' and not owner_voice.model_ready():raise ValueError('Сначала установите модель.')
            py=legacy.python_for(self.project);env=legacy.child_env(py);env['SYLPHIA_OWNER_DEVICE']=self.owner_device
            self.job=self._spawn([str(py),'-u',str(BASE/'owner_voice.py'),action],env);self.owner_job=True;self.owner_status='Подготовка…';threading.Thread(target=self._reader,args=(self.job,True),daemon=True).start();return 'Операция запущена. Следите за уровнем микрофона и подсказками в журнале.'
    def owner_cancel(self):
        with self.lock:
            if self.owner_job and self.job:self.job.terminate();return 'Операция отменяется.'
            return 'Нет активной записи.'
    def set_english_voice(self,voice):
        with self.lock:
            self._busy();voice=str(voice)
            if not re.fullmatch(r'en_(?:[0-9]|[1-9][0-9]|10[0-9]|11[0-7])',voice):raise ValueError('Выберите английский голос.')
            self.en_voice=voice;self._save();return 'Английский голос сохранён.'
    def voice_action(self,action):
        with self.lock:
            self._busy(); speaker=legacy.VOICES[self.voice]; py=legacy.python_for(self.project)
            if action not in ('preview','install','install_english','preview_bilingual','install_search') or (action in ('preview','preview_bilingual') and not speaker):raise ValueError('Выберите голос Silero.')
            env=legacy.child_env(py);env['SYLPHIA_EN_VOICE']=self.en_voice;self.job=self._spawn([str(py),'-u',str(Path(__file__).parent/'voice_worker.py'),action,str(self.project),speaker or 'baya'],env); threading.Thread(target=self._reader,args=(self.job,True),daemon=True).start(); self._log('Silero: '+action); return 'Операция запущена, смотрите журнал.'
    def animation(self,name):
        with self.lock:
            self._busy()
            if name not in STATES+['Автоматически']:raise ValueError('Неизвестная анимация')
            self.preview=name; self._anim('Sleep' if name=='Автоматически' else name);return 'OK'
    def clear_log(self):
        with self.lock:self.logs.clear();return self.seq
    def clear_dialog(self):
        with self.lock:self.dialog.clear();return 'История сеанса очищена.'
    def memory_list(self):
        return {'enabled':self.memory.enabled(),'facts':self.memory.facts(),'turns':self.memory.turns()}
    def memory_change(self,op,value=None):
        with self.lock:
            self._busy()
            if op=='enabled':self.memory.set_enabled(bool(value))
            elif op=='remember':self.memory.remember(value)
            elif op in ('fact','turn'):self.memory.delete(op,value)
            elif op in ('facts','history'):self.memory.clear(op)
            elif op=='new_dialog':self.memory.new_dialog()
            else:raise ValueError('Неизвестная операция.')
            return 'Память обновлена.'
    def _autostart_status(self):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Run') as key:winreg.QueryValueEx(key,'SylphiaWeb05')
            return True
        except (OSError,ImportError):return False
    def autostart(self,enabled):
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,r'Software\Microsoft\Windows\CurrentVersion\Run') as key:
            if enabled:winreg.SetValueEx(key,'SylphiaWeb05',0,winreg.REG_SZ,'wscript.exe "'+str(Path(__file__).parent/'Launch.vbs')+'"')
            else:
                try:winreg.DeleteValue(key,'SylphiaWeb05')
                except FileNotFoundError:pass
        return 'Автозапуск окна '+('включён.' if enabled else 'отключён.')
    def hide_to_tray(self):
        if not self.tray:raise ValueError('Системный трей не доступен.')
        self.window.hide();return 'OK'
    def _close(self):
        with self.lock:
            if self.job:
                self._log("Дождитесь завершения операции Silero перед закрытием.");return False
            if self.proc:
                p=self.proc; self.stop()
                try:p.wait(timeout=3)
                except subprocess.TimeoutExpired:p.kill()
            self.exiting=True
            if self.planner_window is not None:
                threading.Thread(target=self.planner_window.destroy,daemon=True).start()
            if self.tray:threading.Thread(target=self.tray.stop,daemon=True).start()
            return True

class PlannerAPI:
    def __init__(self,controller,day):self._controller=controller;self._day=day
    def initial_day(self):return self._day
    def planner_data(self,day):return self._controller.planner_data(day)
    def planner_task(self,row,done):return self._controller.planner_task(row,done)
    def planner_template(self):return self._controller.planner_template()
    def planner_alarm(self,when,text):return self._controller.planner_alarm(when,text)
    def planner_delete_alarm(self,i):return self._controller.planner_delete_alarm(i)

class API:
    def __init__(self,controller):self._controller=controller
    def snapshot(self,after=0):return self._controller.snapshot(after)
    def configuration(self):return self._controller.configuration()
    def preferences(self,engine,voice,names):return self._controller.preferences(engine,voice,names)
    def set_smart_mode(self,enabled):return self._controller.set_smart_mode(enabled)
    def set_name_free(self,enabled):return self._controller.set_name_free(enabled)
    def set_obsidian(self,enabled,vault):return self._controller.set_obsidian(enabled,vault)
    def obsidian_search(self,query):return self._controller.obsidian_search(query)
    def obsidian_daily(self,day):return self._controller.obsidian_daily(day)
    def open_planner(self):return self._controller.open_planner()
    def set_vad_mode(self,value):return self._controller.set_vad_mode(value)
    def planner_data(self,day):return self._controller.planner_data(day)
    def planner_task(self,row,done):return self._controller.planner_task(row,done)
    def planner_template(self):return self._controller.planner_template()
    def planner_alarm(self,when,text):return self._controller.planner_alarm(when,text)
    def planner_delete_alarm(self,i):return self._controller.planner_delete_alarm(i)
    def set_vision(self,enabled):return self._controller.set_vision(enabled)
    def set_internet(self,enabled,search,model):return self._controller.set_internet(enabled,search,model)
    def store_key(self,key,consent):return self._controller.store_key(key,consent)
    def remove_key(self):return self._controller.remove_key()
    def save_ai(self,model,system):return self._controller.save_ai(model,system)
    def save_targets(self,paths,sites):return self._controller.save_targets(paths,sites)
    def start(self,consent):return self._controller.start(consent)
    def stop(self):return self._controller.stop()
    def interrupt(self):return self._controller.interrupt()
    def set_fast_stt(self,enabled):return self._controller.set_fast_stt(enabled)
    def set_end_pause(self,value):return self._controller.set_end_pause(value)
    def owner_settings(self,enabled,limit):return self._controller.owner_settings(enabled,limit)
    def owner_action(self,action):return self._controller.owner_action(action)
    def owner_set_device(self,device):return self._controller.owner_set_device(device)
    def owner_cancel(self):return self._controller.owner_cancel()
    def set_english_voice(self,voice):return self._controller.set_english_voice(voice)
    def voice_action(self,action):return self._controller.voice_action(action)
    def animation(self,name):return self._controller.animation(name)
    def clear_log(self):return self._controller.clear_log()
    def clear_dialog(self):return self._controller.clear_dialog()
    def memory_list(self):return self._controller.memory_list()
    def memory_change(self,op,value=None):return self._controller.memory_change(op,value)
    def autostart(self,enabled):return self._controller.autostart(enabled)
    def hide_to_tray(self):return self._controller.hide_to_tray()

if __name__=='__main__':
    import ctypes
    from ctypes import wintypes
    mutex=None
    if os.name=='nt':
        k=ctypes.WinDLL('kernel32',use_last_error=True); k.CreateMutexW.argtypes=[ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR]; k.CreateMutexW.restype=wintypes.HANDLE
        mutex=k.CreateMutexW(None,False,'Local\\SylphiaDesktopController')
        if not mutex or ctypes.get_last_error()==183:
            ctypes.windll.user32.MessageBoxW(None,'Закройте другое окно Сильфии, включая версию 0.4.','Сильфия',0x30);sys.exit(1)
    try:
        sys.path.insert(0,str(Path(__file__).parent/'ui_libs'))
        import webview
        c=Controller(); c.window=webview.create_window('Сильфия · Desktop 0.9.4.1',str(WEB/'index.html'),js_api=API(c),width=1200,height=820,min_size=(900,650))
        c.window.events.closing+=c._close
        def init_tray():
            try:
                import pystray
                from PIL import Image
                image=Image.open(BASE/'sylphia.ico').convert('RGBA')
                c.tray=pystray.Icon('sylphia05',image,'Сильфия',pystray.Menu(pystray.MenuItem('Открыть',lambda *_:c.window.show(),default=True),pystray.MenuItem('Остановить помощника',lambda *_:c.stop()),pystray.MenuItem('Выход',lambda *_:c.window.destroy())))
                c.tray.run_detached()
            except Exception as e:
                with c.lock:c.tray=None;c._log('Трей недоступен: '+str(e))
        webview.start(init_tray,gui='edgechromium',debug=False)
    except Exception as e:
        import traceback
        (Path(__file__).parent/'startup-error.txt').write_text(traceback.format_exc(),encoding='utf-8')
        if os.name=='nt':ctypes.windll.user32.MessageBoxW(None,'Не удалось открыть 0.9.4. Проверьте WebView2. Версия 0.4 не изменена.\n'+str(e),'Сильфия',0x10)
        raise
