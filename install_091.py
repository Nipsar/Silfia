"""Update existing 0.9, without modifying models, data, keys, or user settings."""
import os,sys,shutil,json,subprocess
from pathlib import Path
SRC=Path(__file__).resolve().parent
BASE=Path(os.environ['LOCALAPPDATA'])/'SylphiaDesktop'
DST=BASE/'web05'
BACKUP=BASE/'backup_before_091'
FILES={f:'web05/'+f for f in ('controller.py','smart_router.py','web/index.html','web/app.js','planner.py','web/planner.html','web/planner.js')}
FILES['runva_groq.py']='runva_groq.py'

def replace(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True); tmp=dst.with_name(dst.name+'.update-tmp')
    try:shutil.copy2(src,tmp);os.replace(tmp,dst)
    finally:
        if tmp.exists():tmp.unlink()

def restore():
    if not (BACKUP/'complete').is_file():raise RuntimeError('Не найдена резервная копия 0.9.')
    for dest in FILES.values():
        if (BACKUP/dest).is_file():replace(BACKUP/dest,BASE/dest)
        elif (BASE/dest).is_file():(BASE/dest).unlink()
    print('Версия 0.9 восстановлена.',flush=True)

def main():
    if not (DST/'internet_tools.py').is_file() or not (DST/'memory_store.py').is_file() or not (DST/'ui_libs').is_dir():raise RuntimeError('Сначала установите рабочую Сильфию 0.9.')
    if sys.argv[1:]==['--rollback']:restore();return
    if not any(x in (DST/'web/index.html').read_text(encoding='utf-8') for x in ('DESKTOP / 0.9<','DESKTOP / 0.9.1<')):raise RuntimeError('Нужна версия 0.9.')
    for f in ('sylphia.py','avatar_bridge.py','sylphia_silero.py','voice_setup.py','plugin_tts_sylphia_silero.py','speech_patch.py','web05/smart_router.py','web05/controller.py','web05/voice_worker.py','runva_groq.py','interrupt_runtime.py'):
        if not (BASE/f).is_file():raise RuntimeError('Не найден компонент: '+f)
    for f in FILES:
        if not (SRC/f).is_file():raise RuntimeError('Не распакован файл: '+f)
        if f.endswith('.py'):compile((SRC/f).read_text(encoding='utf-8'),f,'exec')
    # Install only the small binary VAD dependency, before replacing files.
    try:import webrtcvad
    except ImportError:
        subprocess.check_call([sys.executable,'-m','pip','install','--only-binary=:all:','webrtcvad-wheels'])
        subprocess.check_call([sys.executable,'-c','import webrtcvad; webrtcvad.Vad(2)'])
    if not (BACKUP/'complete').is_file():
        if BACKUP.exists():shutil.rmtree(BACKUP)
        BACKUP.mkdir()
        for f in FILES.values():
            if (BASE/f).is_file():replace(BASE/f,BACKUP/f)
        (BACKUP/'complete').write_text('ok',encoding='ascii')
    try:
        for src,dest in FILES.items():replace(SRC/src,BASE/dest)
    except Exception:restore();raise
    print('Сильфия 0.9.1 установлена. Модели, память, ключи и анимации сохранены.',flush=True)
if __name__=='__main__':main()
