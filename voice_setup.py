# -*- coding: utf-8 -*-
"""Explicit installation and preview; launched with the Irene Python environment."""
import sys, os, subprocess, tempfile, urllib.request
from pathlib import Path
from sylphia_silero import MODEL_URL, model_path, load_model, synthesize, EN_URL, english_path

def install(project, english=False):
    try:
        import torch
        print('[Silero] PyTorch уже установлен:', torch.__version__, flush=True)
    except ModuleNotFoundError as e:
        if e.name != 'torch': raise
        print('[Silero] Установка CPU PyTorch (может занять время).', flush=True)
        subprocess.check_call([sys.executable,'-m','pip','install','--index-url','https://download.pytorch.org/whl/cpu','torch'])
    path = english_path(project) if english else model_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file():
        tmp = path.with_suffix('.part')
        print('[Silero] Скачивание модели с официального сервера...', flush=True)
        try:
            with urllib.request.urlopen(EN_URL if english else MODEL_URL, timeout=60) as r, tmp.open('wb') as f:
                total=int(r.headers.get('Content-Length') or 0); count=0; prev=-1
                while True:
                    block=r.read(1024*1024)
                    if not block: break
                    f.write(block); count+=len(block)
                    step=int(count/total*20) if total else count//(10*1024*1024)
                    if step!=prev:
                        print(f'[Silero] {count/1024/1024:.1f} МиБ'+(f' / {total/1024/1024:.1f} МиБ' if total else ''),flush=True); prev=step
                if total and count!=total: raise IOError('Модель скачалась не полностью')
            os.replace(tmp,path)
        finally:
            if tmp.exists(): tmp.unlink()
    try:
        load_model(project, "en" if english else "ru")
        with tempfile.TemporaryDirectory() as d:
            synthesize(project,'Hello! One, two, 2026.' if english else 'Привет! Я Сильфия.', 'baya', Path(d)/'test.wav')
    except Exception:
        print('[Silero] Если модель повреждена, удалите только файл '+str(path)+' и повторите установку.',flush=True)
        raise
    print('[Silero] Установка и пробный синтез завершены.',flush=True)

def preview(project,speaker, bilingual=False):
    import winsound
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/'preview.wav'
        synthesize(project,'Привет! 7 плюс 8 равно 15. Hello! How are you today? Python 3.12, GitHub, API. I would like to learn English.' if bilingual else 'Привет! Я Сильфия. Рада тебя слышать. Чем могу помочь сегодня?',speaker,path)
        winsound.PlaySound(str(path),winsound.SND_FILENAME)

if __name__=='__main__':
    action, project, *args = sys.argv[1:]
    if action=='install': install(project)
    elif action=='install_english': install(project,True)
    elif action in ('preview','preview_bilingual'): preview(project,args[0],action=='preview_bilingual')
    else: raise ValueError(action)
