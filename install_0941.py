"""Install the 0.9.4.1 microphone-capture fix with rollback."""
import os,sys,shutil,json
from pathlib import Path
SRC=Path(__file__).resolve().parent
BASE=Path(os.environ['LOCALAPPDATA'])/'SylphiaDesktop'
BACKUP=BASE/'backup_before_0941'
FILES={
 'owner_voice.py':'owner_voice.py',
 'controller.py':'controller.py',
 'web/index.html':'web05/web/index.html',
 'web/app.js':'web05/web/app.js',
}

def replace(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True);tmp=dst.with_name(dst.name+'.update-tmp')
    try:shutil.copy2(src,tmp);os.replace(tmp,dst)
    finally:
        if tmp.exists():tmp.unlink()

def restore():
    manifest=BACKUP/'manifest.json'
    if not manifest.is_file():raise RuntimeError('Нет резервной копии 0.9.4.1.')
    saved=json.loads(manifest.read_text(encoding='utf-8'))
    if set(saved)!=set(FILES.values()):raise RuntimeError('Неполная резервная копия.')
    for dest,exists in saved.items():
        if exists and not (BACKUP/dest).is_file():raise RuntimeError('Нет файла резервной копии: '+dest)
    for dest,exists in saved.items():
        if exists:replace(BACKUP/dest,BASE/dest)
        elif (BASE/dest).is_file():(BASE/dest).unlink()
    print('Предыдущая версия 0.9.4 восстановлена.',flush=True)

def main():
    if sys.argv[1:]==['--rollback']:restore();return
    html=BASE/'web05/web/index.html'
    if not html.is_file() or 'DESKTOP / 0.9.4' not in html.read_text(encoding='utf-8'):
        raise RuntimeError('Нужна установленная Сильфия 0.9.4. Путь: '+str(BASE))
    for src,dest in FILES.items():
        if not (SRC/src).is_file():raise RuntimeError('Не распакован файл: '+src)
        if not (BASE/dest).is_file():raise RuntimeError('Не найден установленный файл: '+dest)
        if src.endswith('.py'):compile((SRC/src).read_text(encoding='utf-8'),src,'exec')
    for name in ('numpy','scipy','webrtcvad','sherpa_onnx','sounddevice'):
        try:__import__(name)
        except ImportError as e:raise RuntimeError('Отсутствует библиотека '+name+'. Проверьте среду Python Сильфии.') from e
    if not (BACKUP/'manifest.json').is_file():
        BACKUP.mkdir(parents=True,exist_ok=True)
        saved={dest:(BASE/dest).is_file() for dest in FILES.values()}
        for dest,exists in saved.items():
            if exists:replace(BASE/dest,BACKUP/dest)
        (BACKUP/'manifest.json').write_text(json.dumps(saved,ensure_ascii=False),encoding='utf-8')
    try:
        for src,dest in FILES.items():replace(SRC/src,BASE/dest)
    except Exception:
        restore();raise
    print('Сильфия 0.9.4.1 установлена. Настройки и голосовые профили не изменены.',flush=True)

if __name__=='__main__':
    try:main()
    except Exception as e:
        print('ОШИБКА: '+str(e),flush=True);sys.exit(1)
