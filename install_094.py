"""Update 0.9.1/0.9.2 -> 0.9.4 with rollback, no settings changes."""
import os,sys,shutil,json,subprocess
from pathlib import Path
SRC=Path(__file__).resolve().parent
BASE=Path(os.environ['LOCALAPPDATA'])/'SylphiaDesktop'
BACKUP=BASE/'backup_before_094'
FILES={'runva_groq.py':'runva_groq.py','lexical_gate.py':'lexical_gate.py','controller.py':'web05/controller.py','web/index.html':'web05/web/index.html','web/planner.html':'web05/web/planner.html','web/app.js':'web05/web/app.js','owner_voice.py':'owner_voice.py'}
def replace(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True);tmp=dst.with_name(dst.name+'.update-tmp')
    try:shutil.copy2(src,tmp);os.replace(tmp,dst)
    finally:
        if tmp.exists():tmp.unlink()
def restore():
    manifest=BACKUP/'manifest.json'
    if not manifest.is_file():raise RuntimeError('Нет резервной копии 0.9.4.')
    saved=json.loads(manifest.read_text(encoding='utf-8'))
    if set(saved)!=set(FILES.values()):raise RuntimeError('Неполная резервная копия.')
    for dest,exists in saved.items():
        if exists and not (BACKUP/dest).is_file():raise RuntimeError('Нет файла резервной копии: '+dest)
    for dest,exists in saved.items():
        if exists:replace(BACKUP/dest,BASE/dest)
        elif (BASE/dest).is_file():(BASE/dest).unlink()
    print('Предыдущая версия восстановлена.',flush=True)
def main():
    if sys.argv[1:]==['--rollback']:restore();return
    html=BASE/'web05/web/index.html'
    if not html.is_file() or not any(x in html.read_text(encoding='utf-8') for x in ('DESKTOP / 0.9.1<','DESKTOP / 0.9.2<','DESKTOP / 0.9.3<','DESKTOP / 0.9.4<')):raise RuntimeError('Нужна установленная версия 0.9.1–0.9.3. Путь: '+str(BASE))
    for src,dest in FILES.items():
        if not (SRC/src).is_file():raise RuntimeError('Не распакован файл: '+src)
        if src not in ('lexical_gate.py','owner_voice.py') and not (BASE/dest).is_file():raise RuntimeError('Не найден установленный файл: '+dest)
        if src.endswith('.py'):compile((SRC/src).read_text(encoding='utf-8'),src,'exec')
    for name in ('numpy','scipy','webrtcvad','sherpa_onnx','sounddevice'):
        try:__import__(name)
        except ImportError as e:raise RuntimeError('Отсутствует библиотека '+name+'. Проверьте установку 0.9.1.') from e
    if not (BACKUP/'manifest.json').is_file():
        BACKUP.mkdir(exist_ok=True)
        saved={dest:(BASE/dest).is_file() for dest in FILES.values()}
        for dest,exists in saved.items():
            if exists:replace(BASE/dest,BACKUP/dest)
        (BACKUP/'manifest.json').write_text(json.dumps(saved),encoding='utf-8')
    try:
        for src,dest in FILES.items():replace(SRC/src,BASE/dest)
    except Exception:restore();raise
    print('Сильфия 0.9.4 установлена. Настройки и память сохранены.',flush=True)
if __name__=='__main__':main()
