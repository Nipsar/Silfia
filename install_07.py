"""Update installed Web UI in place, with rollback. Does not modify Irene plugins."""
import os, sys, shutil, time
from pathlib import Path
SRC=Path(__file__).resolve().parent
FILES=('controller.py','smart_router.py','smart_bridge.py','memory_store.py','web/index.html','web/app.js')
BASE=Path(os.environ['LOCALAPPDATA'])/'SylphiaDesktop'
DST=BASE/'web05'
BACKUP=DST/'backup_before_07'

def replace(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    tmp=dst.with_name(dst.name+'.update-tmp')
    try:shutil.copy2(src,tmp);os.replace(tmp,dst)
    finally:
        if tmp.exists():tmp.unlink()

def restore():
    if not (BACKUP/'complete').is_file():raise RuntimeError('Не найдена резервная копия 0.6.')
    for f in FILES:
        if (BACKUP/f).is_file():replace(BACKUP/f,DST/f)
        elif (DST/f).is_file():(DST/f).unlink()
    print('Интерфейс 0.6 восстановлен. Откройте старый ярлык.',flush=True)

def main():
    if not (DST/'controller.py').is_file() or not (DST/'ui_libs').is_dir():raise RuntimeError('Сначала установите рабочую Сильфию 0.6.')
    if sys.argv[1:]==['--rollback']:
        restore();return
    if not (DST/'smart_router.py').is_file():raise RuntimeError('Сначала установите Сильфию 0.6.')
    for f in ('avatar_bridge.py','speech_patch.py','sylphia.py'):
        if not (BASE/f).is_file():raise RuntimeError('Не найден компонент: '+f)
    for f in FILES:
        if not (SRC/f).is_file():raise RuntimeError('Не распакован файл: '+f)
        if f.endswith('.py'):compile((SRC/f).read_text(encoding='utf-8'),f,'exec')
    if not (BACKUP/'complete').is_file():
        if BACKUP.exists():shutil.rmtree(BACKUP)
        BACKUP.mkdir()
        for f in FILES:
            if (DST/f).is_file():
                (BACKUP/f).parent.mkdir(parents=True,exist_ok=True);shutil.copy2(DST/f,BACKUP/f)
        (BACKUP/'complete').write_text('ok',encoding='ascii')
    try:
        for f in FILES:replace(SRC/f,DST/f)
    except Exception:
        restore();raise
    print('Сильфия 0.7 установлена. Модели, анимации, ключи и плагины не изменены.',flush=True)

if __name__=='__main__':main()
