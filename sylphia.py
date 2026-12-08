# -*- coding: utf-8 -*-
"""Desktop controller for an existing Irene installation; no extra pip packages."""
import os, sys, json, shutil, subprocess, threading, queue, time, re, traceback
from pathlib import Path
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from secure_key import load_key, save_key, delete_key
from speech_patch import ensure_voice_patch
from avatar_player import AvatarPlayer, LABELS

BASE = Path(__file__).resolve().parent
SETTINGS = BASE / 'desktop.json'
KEY_FILE = BASE / 'groq-key.dpapi'
DEFAULT = Path.home() / 'Irene' / 'Irene-Voice-Assistant'
BG='#101722'; PANEL='#182333'; EDGE='#29394c'; TEXT='#e8f3f7'; MUTED='#94aabe'; ACCENT='#7de5dd'; RED='#ff8e91'
NAMES = {'Сильф + Сильфия': 'сильф|сильфа|сильфия|сильфию|сильфии', 'Сильф': 'сильф|сильфа|сильфу', 'Сильфия': 'сильфия|сильфию|сильфии', 'Ирина': 'ирина|ирины|ирину'}
VOICES = {'Прежний голос': '', 'Бая · Silero': 'baya', 'Ксения · Silero': 'kseniya', 'Ксения (Xenia) · Silero': 'xenia'}
GROQ_ENGINE = 'Whisper · Groq (облако)'
ENGINES = {GROQ_ENGINE: 'runva_groq.py', 'Vosk · Sherpa-ONNX (новый)': 'runva_vosk_sherpa.py', 'Vosk · классический': 'runva_vosk.py'}

def load_settings():
    try: return json.loads(SETTINGS.read_text(encoding='utf-8'))
    except (OSError, ValueError): return {}

def write_json(path, data):
    tmp = path.with_name(path.name + '.sylphia.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=4)+'\n', encoding='utf-8')
    os.replace(tmp, path)

def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def set_wake_name(project, name):
    path = project / 'options' / 'core.json'
    data = read_json(path)
    if not isinstance(data, dict) or 'voiceAssNames' not in data:
        raise ValueError('В core.json не найден параметр voiceAssNames. Настройки не изменены.')
    backup = path.with_name('core.sylphia-backup.json.bak')
    if not backup.exists(): shutil.copy2(path, backup)
    data['voiceAssNames'] = NAMES[name]
    write_json(path, data)
    return backup

def set_tts(project, speaker):
    path = project / 'options' / 'core.json'
    data = read_json(path)
    if not isinstance(data, dict) or 'ttsEngineId' not in data:
        raise ValueError('В core.json не найден ttsEngineId.')
    backup = path.with_name('core.before-silero.json.bak')
    is_silero = lambda v: str(v).startswith('sylphia_silero_')
    if speaker:
        if not (project/'models'/'sylphia-silero'/'v5_ru.pt').is_file():
            raise ValueError('Сначала установите Silero кнопкой в панели голоса.')
        if not is_silero(data['ttsEngineId']):
            shutil.copy2(path, backup)
        for name in ('plugin_tts_sylphia_silero.py','sylphia_silero.py'):
            shutil.copy2(BASE/name, project/'plugins'/name)
        data['ttsEngineId'] = 'sylphia_silero_'+speaker
        if 'ttsEngineId2' in data: data['ttsEngineId2'] = data['ttsEngineId']
        write_json(path,data)
    elif is_silero(data['ttsEngineId']):
        if not backup.is_file(): raise ValueError('Не найдена резервная копия прежнего голоса.')
        old = read_json(backup)
        for key in ('ttsEngineId','ttsEngineId2'):
            if key in old: data[key] = old[key]
            else: data.pop(key,None)
        write_json(path,data)

def child_env(python):
    prefix = python.parent
    env = os.environ.copy()
    paths = [prefix, prefix/'Library'/'mingw-w64'/'bin', prefix/'Library'/'usr'/'bin', prefix/'Library'/'bin', prefix/'Scripts', prefix/'bin']
    env['PATH'] = os.pathsep.join([str(p) for p in paths] + [env.get('PATH','')])
    env['CONDA_PREFIX'] = str(prefix)
    env['PYTHONUTF8'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUNBUFFERED'] = '1'
    return env

def python_for(project):
    return project.parent/'installer_files'/'env'/'python.exe'

class Desktop:
    def __init__(self, root):
        self.root=root; self.process=None; self.events=queue.Queue(); self.generation=0; self.stopping=False; self.closing=False
        self.voice_job=None; self.voice_events=queue.Queue(); self.groq_key=''; self.key_error=False; self.config=load_settings(); self.project=Path(self.config.get('project',str(DEFAULT)))
        try: self.groq_key=load_key(KEY_FILE)
        except Exception: self.key_error=True
        self.key_var=tk.StringVar(value=self.groq_key)
        self.key_status=tk.StringVar(value='Ключ сохранён и защищён Windows.' if self.groq_key else ('Не удалось прочитать ключ. Введите новый.' if self.key_error else 'Вставьте ключ один раз.'))
        self.cloud_consent=tk.BooleanVar(value=bool(self.groq_key))
        self.engine=tk.StringVar(value=self.config.get('engine','Vosk · Sherpa-ONNX (новый)'))
        if self.engine.get() not in ENGINES: self.engine.set('Vosk · Sherpa-ONNX (новый)')
        self.voice=tk.StringVar(value=self.config.get('voice','Прежний голос')); self.voice_status=tk.StringVar(value='');
        if self.voice.get() not in VOICES: self.voice.set('Прежний голос')
        self.name=tk.StringVar(value='Сильф + Сильфия'); self.status=tk.StringVar(value='Остановлена'); self.detail=tk.StringVar(value='Нажмите «Запустить», чтобы включить голосового помощника.'); self.last=tk.StringVar(value='Здесь появится последняя распознанная команда.'); self.current_name=tk.StringVar(); self.avatar_images=[]; self.avatar_signature=None
        self.anim=None; self.anim_state="Sleep"; self.anim_until=0; self.processing=False; self.speaking=0; self.preview=tk.StringVar(value="Автоматически"); self.anim_label=tk.StringVar(value="Спит")
        root.title('Сильфия · голосовой помощник'); root.geometry('1080x820'); root.minsize(900,700); root.configure(bg=BG)
        try: root.iconbitmap(str(BASE/'sylphia.ico'))
        except tk.TclError: pass
        root.protocol('WM_DELETE_WINDOW', self.close)
        style=ttk.Style(root); style.theme_use('clam'); style.configure('Syl.TCombobox', fieldbackground=PANEL,background=EDGE,foreground=TEXT,arrowcolor=ACCENT,bordercolor=EDGE,lightcolor=EDGE,darkcolor=EDGE,padding=6); style.map('Syl.TCombobox',fieldbackground=[('readonly',PANEL)],foreground=[('readonly',TEXT)],selectbackground=[('readonly',PANEL)],selectforeground=[('readonly',TEXT)])
        root.option_add('*TCombobox*Listbox.background', PANEL); root.option_add('*TCombobox*Listbox.foreground', TEXT); root.option_add('*TCombobox*Listbox.selectBackground', EDGE)
        self.build(); self.refresh_name(); self.root.after(100,self.poll); self.root.after(100,self.refresh_avatar)
    def label(self,parent,text='',size=10,color=TEXT,**kw):
        return tk.Label(parent,text=text,font=('Segoe UI',size),fg=color,bg=kw.pop('bg',PANEL),anchor='w',**kw)
    def button(self,parent,text,cmd,primary=False):
        return tk.Button(parent,text=text,command=cmd,font=('Segoe UI',10,'bold' if primary else 'normal'),bg=ACCENT if primary else EDGE,fg=BG if primary else TEXT,activebackground='#a0f4ed' if primary else '#38516a',activeforeground=BG if primary else TEXT,disabledforeground=MUTED,relief='flat',bd=0,padx=14,pady=6,cursor='hand2')
    def build(self):
        r=self.root
        top=tk.Frame(r,bg=BG); top.pack(fill='x',padx=24,pady=(18,12))
        self.label(top,'С И Л Ь Ф И Я',23,ACCENT,bg=BG).pack(side='left')
        self.label(top,'VOICE ASSISTANT  /  0.4',10,MUTED,bg=BG).pack(side='right')
        body=tk.Frame(r,bg=BG); body.pack(fill='both',expand=True,padx=24,pady=(0,14)); body.columnconfigure(0,weight=0,minsize=300); body.columnconfigure(1,weight=1); body.rowconfigure(0,weight=1)
        left=tk.Frame(body,bg=PANEL,padx=16,pady=16); left.grid(row=0,column=0,sticky='nsew',padx=(0,12)); right=tk.Frame(body,bg=PANEL,padx=16,pady=16); right.grid(row=0,column=1,sticky='nsew')
        self.avatar=tk.Canvas(left,width=270,height=160,bg=BG,highlightthickness=0)
        self.avatar.pack(fill='both',expand=True,pady=(0,8))
        for width in (112,144,176,208,240,272,304):
            try: self.avatar_images.append(tk.PhotoImage(file=str(BASE/f'avatar_{width}.png')))
            except tk.TclError: pass
        self.avatar.bind('<Configure>',lambda event:self.draw_avatar())
        try: self.anim=AvatarPlayer(self.avatar,BASE/'avatar_frames.zip')
        except (OSError,ValueError,KeyError): self.anim=None
        tk.Label(left,textvariable=self.anim_label,font=('Segoe UI',10),fg=ACCENT,bg=PANEL).pack(fill='x',pady=(0,3))
        self.preview_box=ttk.Combobox(left,textvariable=self.preview,values=['Автоматически']+list(LABELS),state='readonly',style='Syl.TCombobox',width=20)
        self.preview_box.pack(fill='x',pady=(0,7)); self.preview_box.bind('<<ComboboxSelected>>',self.preview_changed)
        self.status_label=tk.Label(left,textvariable=self.status,font=('Segoe UI',18,'bold'),fg=ACCENT,bg=PANEL,wraplength=235); self.status_label.pack(fill='x')
        tk.Label(left,textvariable=self.detail,font=('Segoe UI',10),fg=MUTED,bg=PANEL,wraplength=235,justify='center').pack(fill='x',pady=(3,8))
        self.start_btn=self.button(left,'▶  Запустить',self.start,True); self.start_btn.pack(fill='x',pady=(0,6))
        self.stop_btn=self.button(left,'■  Остановить',self.stop); self.stop_btn.pack(fill='x'); self.stop_btn.configure(state='disabled')
        self.label(right,'Последняя команда',12,ACCENT).pack(fill='x'); tk.Label(right,textvariable=self.last,font=('Segoe UI',13),fg=TEXT,bg=EDGE,wraplength=450,justify='left',anchor='w',padx=12,pady=8).pack(fill='x',pady=(5,9))
        self.key_panel=tk.Frame(right,bg=BG,padx=12,pady=6)
        self.key_panel.pack(fill='x',pady=(0,12))
        titlebar=tk.Frame(self.key_panel,bg=BG); titlebar.pack(fill='x')
        self.label(titlebar,'Groq API',12,ACCENT,bg=BG).pack(side='left')
        self.label(titlebar,'WHISPER',9,MUTED,bg=BG).pack(side='right')
        line=tk.Frame(self.key_panel,bg=BG); line.pack(fill='x',pady=(7,4))
        self.key_entry=tk.Entry(line,textvariable=self.key_var,show='•',font=('Segoe UI',11),bg=EDGE,fg=TEXT,insertbackground=TEXT,relief='flat',highlightthickness=1,highlightbackground=EDGE,highlightcolor=ACCENT)
        self.key_entry.pack(side='left',fill='both',expand=True,ipady=5,padx=(0,6))
        self.paste_btn=self.button(line,'Вставить',self.paste_key); self.paste_btn.pack(side='left',padx=(0,5))
        self.key_save_btn=self.button(line,'Сохранить',self.store_key,True); self.key_save_btn.pack(side='left')
        self.key_entry.bind('<Control-v>',self.paste_key); self.key_entry.bind('<Control-V>',self.paste_key); self.key_entry.bind('<Shift-Insert>',self.paste_key)
        self.key_entry.bind('<Return>',lambda e:self.store_key())
        foot=tk.Frame(self.key_panel,bg=BG); foot.pack(fill='x')
        tk.Label(foot,textvariable=self.key_status,font=('Segoe UI',9),fg=MUTED,bg=BG,anchor='w',wraplength=340,justify='left').pack(side='left',fill='x',expand=True)
        self.key_delete_btn=self.button(foot,'Удалить ключ',self.remove_key); self.key_delete_btn.pack(side='right')
        self.consent_btn=tk.Checkbutton(self.key_panel,text='Разрешаю отправлять распознавателю фразы с микрофона, в том числе без имени.',variable=self.cloud_consent,bg=BG,fg=MUTED,selectcolor=EDGE,activebackground=BG,activeforeground=TEXT,font=('Segoe UI',9),wraplength=460,justify='left',anchor='w')
        self.consent_btn.pack(fill='x',pady=(3,0))
        self.key_controls=(self.key_entry,self.paste_btn,self.key_save_btn,self.key_delete_btn,self.consent_btn)
        voice_panel=tk.Frame(right,bg=BG,padx=12,pady=6); voice_panel.pack(fill='x',pady=(0,7))
        self.label(voice_panel,'Голос Сильфии',12,ACCENT,bg=BG).pack(fill='x')
        vrow=tk.Frame(voice_panel,bg=BG); vrow.pack(fill='x',pady=(4,3))
        self.voice_box=ttk.Combobox(vrow,textvariable=self.voice,values=list(VOICES),state='readonly',style='Syl.TCombobox',width=23); self.voice_box.pack(side='left',fill='x',expand=True,padx=(0,6)); self.voice_box.bind('<<ComboboxSelected>>',lambda e:self.save())
        self.install_voice_btn=self.button(vrow,'Установить Silero',lambda:self.voice_action('install')); self.install_voice_btn.pack(side='left',padx=(0,5))
        self.preview_voice_btn=self.button(vrow,'Прослушать',lambda:self.voice_action('preview'),True); self.preview_voice_btn.pack(side='left')
        tk.Label(voice_panel,textvariable=self.voice_status,font=('Segoe UI',9),fg=MUTED,bg=BG,anchor='w',justify='left',wraplength=480).pack(fill='x')
        header=tk.Frame(right,bg=PANEL); header.pack(fill='x'); self.label(header,'Журнал работы',12).pack(side='left'); self.button(header,'Очистить',self.clear).pack(side='right')
        logframe=tk.Frame(right,bg=PANEL); logframe.pack(fill='both',expand=True,pady=(4,0)); scroll=ttk.Scrollbar(logframe); scroll.pack(side='right',fill='y'); self.log=tk.Text(logframe,bg=BG,fg=TEXT,insertbackground=TEXT,font=('Consolas',10),height=7,relief='flat',padx=10,pady=10,wrap='word',state='disabled',yscrollcommand=scroll.set); self.log.pack(fill='both',expand=True); scroll.configure(command=self.log.yview); self.log.tag_config('error',foreground=RED); self.log.tag_config('ok',foreground=ACCENT)
        bottom=tk.Frame(r,bg=BG); bottom.pack(side='bottom',fill='x',padx=24,pady=(0,12),before=body)
        settings=tk.Frame(bottom,bg=PANEL,padx=12,pady=8); settings.pack(fill='x')
        settings.columnconfigure(0,weight=1); settings.columnconfigure(1,weight=1)
        engine_area=tk.Frame(settings,bg=PANEL); engine_area.grid(row=0,column=0,sticky='ew',padx=(0,12))
        self.label(engine_area,'РАСПОЗНАВАНИЕ РЕЧИ',9,MUTED).pack(fill='x')
        self.engine_box=ttk.Combobox(engine_area,textvariable=self.engine,values=list(ENGINES),state='readonly',style='Syl.TCombobox',width=23); self.engine_box.pack(fill='x',pady=(4,0)); self.engine_box.bind('<<ComboboxSelected>>',self.engine_changed)
        name_area=tk.Frame(settings,bg=PANEL); name_area.grid(row=0,column=1,sticky='ew')
        self.label(name_area,'ИМЯ ДЛЯ ГОЛОСОВЫХ КОМАНД',9,MUTED).pack(fill='x')
        name_row=tk.Frame(name_area,bg=PANEL); name_row.pack(fill='x',pady=(4,0))
        self.name_box=ttk.Combobox(name_row,textvariable=self.name,values=list(NAMES),state='readonly',style='Syl.TCombobox',width=18); self.name_box.pack(side='left',fill='x',expand=True,padx=(0,6))
        self.apply_btn=self.button(name_row,'Применить имя',self.apply_name); self.apply_btn.pack(side='left')
        tk.Label(settings,textvariable=self.current_name,font=('Segoe UI',9),fg=MUTED,bg=PANEL,anchor='w',wraplength=750,justify='left').grid(row=1,column=0,columnspan=2,sticky='ew',pady=(4,0))
        pathrow=tk.Frame(bottom,bg=BG); pathrow.pack(fill='x',pady=(4,0))
        self.path_label=self.label(pathrow,str(self.project),9,MUTED,bg=BG); self.path_label.pack(side='left',fill='x',expand=True); self.button(pathrow,'Папка установки…',self.choose).pack(side='right')
        self.log_header=header
        self.engine_changed(save=False)
        self.refresh_voice()
        self.add_log('Интерфейс готов. Перед запуском закройте старое окно Ирины, если оно ещё открыто.')
    def engine_changed(self,event=None,save=True):
        if self.engine.get()==GROQ_ENGINE:
            self.key_panel.pack(fill='x',pady=(0,7),before=self.log_header)
        else:
            self.key_panel.pack_forget()
        if save: self.save()
    def paste_key(self,event=None):
        if self.process is not None: return 'break'
        try: value=self.root.clipboard_get().strip()
        except tk.TclError:
            self.key_status.set('Буфер обмена пуст или недоступен.'); return 'break'
        if value:
            self.key_var.set(value); self.key_status.set('Ключ вставлен. Нажмите «Сохранить».')
        self.key_entry.focus_set()
        return 'break'
    def store_key(self):
        if self.process is not None: return False
        key=self.key_var.get().strip()
        if not key.startswith('gsk_') or len(key)<20 or any(c.isspace() for c in key):
            self.key_status.set('Нужен ключ Groq, начинающийся с gsk_.'); return False
        if not self.cloud_consent.get():
            self.key_status.set('Подтвердите отправку аудио в Groq.'); return False
        try: save_key(KEY_FILE,key)
        except Exception:
            self.key_status.set('Не удалось сохранить ключ в Windows.'); return False
        self.groq_key=key; self.key_var.set(key); self.key_status.set('Ключ сохранён и защищён Windows.'); return True
    def remove_key(self):
        if self.process is not None: return
        try: delete_key(KEY_FILE)
        except OSError:
            self.key_status.set('Не удалось удалить ключ.'); return
        self.groq_key=''; self.key_var.set(''); self.cloud_consent.set(False); self.key_status.set('Ключ удалён с этого компьютера.')
    def set_key_controls(self,enabled):
        for widget in self.key_controls: widget.config(state='normal' if enabled else 'disabled')
    def save(self):
        try: write_json(SETTINGS,{'project':str(self.project),'engine':self.engine.get(),'voice':self.voice.get()})
        except OSError as e: self.add_log(f'Не удалось сохранить настройки: {e}','error')
    def choose(self):
        if self.process is not None or self.voice_job is not None: messagebox.showinfo('Сильфия','Сначала остановите помощника или дождитесь установки.'); return
        folder=filedialog.askdirectory(initialdir=str(self.project if self.project.exists() else Path.home()),title='Выберите папку Irene-Voice-Assistant')
        if folder: self.project=Path(folder); self.path_label.config(text=str(self.project)); self.save(); self.refresh_name(); self.refresh_voice()
    def refresh_name(self):
        try:
            current=read_json(self.project/'options'/'core.json')['voiceAssNames']; self.current_name.set('Сейчас: '+str(current).replace('|',', '))
            for k,v in NAMES.items():
                if v==current: self.name.set(k); break
        except (OSError,ValueError,KeyError,TypeError): self.current_name.set('Имя пока не прочитано из core.json')
    def apply_name(self):
        if self.process is not None: messagebox.showinfo('Сильфия','Сначала остановите помощника.'); return
        try:
            backup=set_wake_name(self.project,self.name.get()); self.refresh_name(); self.add_log('Имя активации изменено. Резервная копия: '+str(backup),'ok'); messagebox.showinfo('Сильфия','Имя сохранено. Запустите помощника. Старые настройки сохранены в резервной копии.')
        except Exception as e: messagebox.showerror('Не удалось изменить имя',str(e))
    def add_log(self,text,tag=None):
        if self.groq_key: text=text.replace(self.groq_key,'***')
        text=re.sub(r'gsk_[A-Za-z0-9_-]{16,}','***',text)
        text=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',text).rstrip('\r\n'); self.log.configure(state='normal'); self.log.insert('end',text+'\n',tag or ()); lines=int(self.log.index('end-1c').split('.')[0]);
        if lines>1600: self.log.delete('1.0',f'{lines-1300}.0')
        self.log.see('end'); self.log.configure(state='disabled')
    def clear(self): self.log.configure(state='normal'); self.log.delete('1.0','end'); self.log.configure(state='disabled')
    def refresh_voice(self):
        found=(self.project/'models'/'sylphia-silero'/'v5_ru.pt').is_file()
        self.voice_status.set('Файл модели найден. Выберите голос; применяется при запуске.' if found else 'Silero ещё не скачан. Установите один раз; затем работает офлайн.')
    def voice_controls(self, enabled):
        self.voice_box.config(state='readonly' if enabled else 'disabled')
        for w in (self.install_voice_btn,self.preview_voice_btn): w.config(state='normal' if enabled else 'disabled')
    def voice_action(self, action):
        if self.process is not None or self.voice_job is not None: return
        speaker=VOICES[self.voice.get()]
        if action=='preview' and not speaker:
            self.voice_status.set('Выберите один из голосов Silero для прослушивания.'); return
        if action=='install' and not messagebox.askyesno('Silero','Установить CPU PyTorch (если отсутствует) и скачать модель Silero? Интернет нужен только для установки.'): return
        py=python_for(self.project)
        if not py.is_file(): self.voice_status.set('Python не найден. Проверьте папку установки.'); return
        try:
            job=subprocess.Popen([str(py),'-u',str(BASE/'voice_setup.py'),action,str(self.project),speaker],cwd=str(self.project),env=child_env(py),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except OSError as e: self.voice_status.set(str(e)); return
        self.voice_job=job; self.voice_controls(False); self.start_btn.config(state='disabled')
        self.voice_status.set('Установка — ход работы в журнале.' if action=='install' else 'Синтез и воспроизведение примера…')
        def read():
            try:
                for line in job.stdout: self.voice_events.put(('line',line))
            finally:
                job.stdout.close(); self.voice_events.put(('done',job.wait()))
        threading.Thread(target=read,daemon=True).start()
    def poll_voice(self):
        for _ in range(100):
            try: kind,value=self.voice_events.get_nowait()
            except queue.Empty: break
            if kind=='line': self.add_log(value)
            else:
                self.voice_job=None; self.voice_controls(True); self.start_btn.config(state='normal')
                if value==0: self.refresh_voice(); self.add_log('[Silero] Операция завершена.','ok')
                else: self.voice_status.set('Ошибка Silero. Подробности в журнале.'); self.add_log('[Silero] Код завершения: '+str(value),'error')
    def start(self):
        if self.process is not None or self.voice_job is not None: return
        py=python_for(self.project); cloud=self.engine.get()==GROQ_ENGINE; script=(BASE if cloud else self.project)/ENGINES[self.engine.get()]
        if not py.is_file() or not script.is_file(): messagebox.showerror('Файл не найден',f'Проверьте путь установки:\n{py}\n{script}'); return
        env=child_env(py)
        if cloud:
            if not self.cloud_consent.get():
                self.key_status.set('Подтвердите отправку аудио в Groq.'); return
            if not self.groq_key or self.key_var.get().strip()!=self.groq_key:
                if not self.store_key(): self.key_entry.focus_set(); return
            env['SYLPHIA_GROQ_KEY']=self.groq_key
        else:
            env.pop('SYLPHIA_GROQ_KEY',None)
        try:
            result=ensure_voice_patch(self.project)
            if result: self.add_log(result)
        except Exception as e:
            self.add_log('Очистка озвучки не установлена: '+str(e),'error')
        try: set_tts(self.project,VOICES[self.voice.get()])
        except Exception as e: self.voice_status.set(str(e)); self.add_log('Ошибка выбора голоса: '+str(e),'error'); return
        self.save(); self.generation+=1; gen=self.generation
        try:
            self.process=subprocess.Popen([str(py),'-u',str(BASE/'avatar_bridge.py'),str(script)],cwd=str(self.project),env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except OSError as e: self.add_log(str(e),'error'); messagebox.showerror('Ошибка запуска',str(e)); return
        self.stopping=False; self.status.set('Запускается'); self.detail.set('Загрузка модели и инициализация ядра.'); self.last.set('Ожидание команды…'); self.start_btn.config(state='disabled'); self.stop_btn.config(state='normal'); self.engine_box.config(state='disabled'); self.apply_btn.config(state='disabled'); self.add_log(f'\n[{datetime.now():%H:%M:%S}] Запуск: {script.name}','ok')
        self.preview.set("Автоматически"); self.preview_box.config(state="disabled"); self.processing=False; self.speaking=0; self.set_animation("WakeUp",2.4)
        self.set_key_controls(False)
        self.voice_controls(False)
        threading.Thread(target=self.read_output,args=(self.process,gen),daemon=True).start()
    def read_output(self,proc,gen):
        try:
            for line in proc.stdout: self.events.put((gen,'line',line))
        except Exception as e: self.events.put((gen,'line',str(e)))
        finally:
            if proc.stdout: proc.stdout.close()
            self.events.put((gen,'exit',proc.wait()))
    def stop(self):
        p=self.process
        if p is None or self.stopping: return
        self.stopping=True; self.set_animation('Sleep'); self.status.set('Остановка…'); self.detail.set('Завершается процесс помощника.'); self.stop_btn.config(state='disabled')
        try: p.terminate()
        except OSError as e: self.add_log(str(e),'error')
        self.root.after(2000,lambda:self.force_stop(p))
    def force_stop(self,p):
        if p.poll() is None:
            try:p.kill()
            except OSError:pass
    def poll(self):
        self.poll_voice()
        for _ in range(150):
            try: gen,kind,value=self.events.get_nowait()
            except queue.Empty:break
            if gen!=self.generation:continue
            if kind=='line':
                s=value.strip(); low=s.lower()
                if s.startswith('[SYLPHIA_AVATAR] '):
                    if not self.stopping: self.avatar_event(s.split()[-1])
                    continue
                self.add_log(s,'error' if ('traceback' in low or 'http 503' in low or 'error:' in low) else None)
                if not self.stopping:
                    if 'downloading' in low or 'fetching' in low: self.detail.set('Скачивание модели. Следите за журналом.')
                    if 'started! please speak' in low: self.status.set('Слушаю'); self.detail.set('Микрофон готов. Произнесите команду.'); self.set_animation('Idle') if self.anim_state!='WakeUp' else None
                    if low.startswith('[groq] распознаю'): self.avatar_event('recognizing')
                    if low.startswith('[groq] error:') or ('[ирина ai]' in low and ('ошибка' in low or 'http 503' in low)): self.set_animation('Error',2.0)
                    if 'проверьте groq api-ключ' in low: self.key_status.set('Groq отклонил ключ. Вставьте новый и сохраните.')
                    if low.startswith('[groq] http 200') and self.anim_state=='Thinking' and not self.processing: self.set_animation('Idle')
                    if low.startswith('[groq] распознано:'):
                        self.status.set('Активна'); self.detail.set('Речь распознана через Whisper.'); self.last.set(s.split(':',1)[-1].strip()); self.set_animation('Idle')
                    if 'input (cmd' in low or low.startswith('input:') or low.startswith('input (in context):'):
                        self.status.set('Активна'); self.detail.set('Получена распознанная команда.'); self.last.set(s.split(':',1)[-1].strip())
            else:
                self.set_key_controls(True)
                self.voice_controls(True)
                self.preview_box.config(state='readonly'); self.processing=False; self.speaking=0
                self.set_animation('Sleep' if self.stopping or value==0 else 'Error')
                expected=self.stopping; self.process=None; self.stopping=False; self.status.set('Остановлена' if expected or value==0 else 'Ошибка запуска'); self.detail.set('Процесс завершён.' if expected else f'Код завершения: {value}. Подробности в журнале.'); self.add_log(f'Процесс завершён ({value}).',None if expected or value==0 else 'error'); self.start_btn.config(state='normal'); self.stop_btn.config(state='disabled'); self.engine_box.config(state='readonly'); self.apply_btn.config(state='normal')
                if self.closing: self.root.destroy(); return
        self.root.after(100,self.poll)
    def preview_changed(self,event=None):
        if self.process is not None: return
        selected=self.preview.get(); self.set_animation('Sleep' if selected=='Автоматически' else selected)
    def set_animation(self,state,hold=0):
        self.anim_state=state; self.anim_until=time.monotonic()+hold if hold else 0
        self.anim_label.set(LABELS[state]); self.avatar_signature=None
        if self.anim: self.anim.set(state)
    def avatar_event(self,name):
        if name=='listening': self.set_animation('Listening')
        elif name=='recognizing': self.set_animation('Thinking',35)
        elif name=='processing': self.processing=True; self.set_animation('Thinking')
        elif name=='speaking': self.speaking+=1; self.set_animation('Speaking')
        elif name=='spoken':
            self.speaking=max(0,self.speaking-1)
            if not self.speaking and self.anim_state!='Error': self.set_animation('Thinking' if self.processing else 'Idle')
        elif name in ('done','confused','happy'):
            self.processing=False
            if not self.speaking and self.anim_state!='Error':
                self.set_animation('Confused',3.2) if name=='confused' else self.set_animation('Happy',2) if name=='happy' else self.set_animation('Idle')
        elif name=='error': self.set_animation('Error',2)
    def draw_avatar(self):
        if self.anim:
            try: self.anim.tick(); return
            except (OSError,tk.TclError,KeyError,ValueError): self.anim=None; self.avatar_signature=None
        c=self.avatar
        w,h=c.winfo_width(),c.winfo_height()
        active=self.process is not None and not self.stopping
        signature=(w,h,active)
        if self.avatar_signature==signature or w<2 or h<2: return
        self.avatar_signature=signature
        c.delete('all')
        cx=w/2
        radius=min(w*.44,h*.37)
        cy=h*.43
        colors=('#233844','#294a52','#385f65') if active else ('#1c2a37','#253745','#324452')
        for i,color in enumerate(colors):
            rr=radius*(1-i*.17)
            c.create_oval(cx-rr,cy-rr,cx+rr,cy+rr,fill=color,outline='')
        fits=[im for im in self.avatar_images if im.width()<=w-8 and im.height()<=h-12]
        if fits:
            image=fits[-1]
            c.create_image(cx,h-5,image=image,anchor='s',tags='portrait')
        elif self.avatar_images:
            # Very small windows: keep the full silhouette, never crop the head.
            original=self.avatar_images[0]
            factor=max(1,(original.width()+max(1,w-8)-1)//max(1,w-8),(original.height()+max(1,h-12)-1)//max(1,h-12))
            self.avatar_small=original.subsample(factor,factor)
            c.create_image(cx,h-5,image=self.avatar_small,anchor='s',tags='portrait')
        else:
            c.create_text(cx,h/2,text='Аватар не найден',fill=MUTED,font=('Segoe UI',11))
        c.create_rectangle(1,1,w-1,h-1,outline=ACCENT if active else EDGE,width=1)
    def refresh_avatar(self):
        if self.anim_until and time.monotonic()>=self.anim_until:
            self.set_animation('Idle' if self.process is not None and not self.stopping else 'Sleep')
        self.draw_avatar()
        self.root.after(40,self.refresh_avatar)
    def close(self):
        if self.voice_job is not None: messagebox.showinfo("Сильфия","Дождитесь завершения установки или прослушивания."); return
        if self.process is None:self.root.destroy();return
        if messagebox.askyesno('Закрыть Сильфию','Остановить голосового помощника и закрыть приложение?'):
            self.closing=True; self.stop()

if __name__=='__main__':
    try:
        if os.name=='nt':
            import ctypes
            from ctypes import wintypes
            kernel=ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.CreateMutexW.argtypes=[ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR]
            kernel.CreateMutexW.restype=wintypes.HANDLE
            mutex=kernel.CreateMutexW(None,False,'Local\\SylphiaDesktopController')
            if ctypes.get_last_error()==183:
                ctypes.windll.user32.MessageBoxW(None,'Сильфия уже открыта.','Сильфия',0x40); sys.exit(0)
        root=tk.Tk(); app=Desktop(root); root.mainloop()
    except Exception:
        error=traceback.format_exc(); (BASE/'desktop-error.log').write_text(error,encoding='utf-8')
        if os.name=='nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,'Ошибка интерфейса. Подробности: '+str(BASE/'desktop-error.log'),'Сильфия',0x10)
        else: raise
