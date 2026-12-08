"""Update existing 0.8, without modifying models, data, keys, or user settings."""
import os,sys,shutil,json
from pathlib import Path
SRC=Path(__file__).resolve().parent
BASE=Path(os.environ['LOCALAPPDATA'])/'SylphiaDesktop'
DST=BASE/'web05'
BACKUP=BASE/'backup_before_081'
FILES={**{f:'web05/'+f for f in ('controller.py','smart_router.py','internet_tools.py','voice_worker.py','search_worker.py','web/index.html','web/app.js')},**{f:f for f in ('sylphia_silero.py','plugin_tts_sylphia_silero.py','voice_setup.py','speech_patch.py','runva_groq.py')}}

def replace(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True); tmp=dst.with_name(dst.name+'.update-tmp')
    try:shutil.copy2(src,tmp);os.replace(tmp,dst)
    finally:
        if tmp.exists():tmp.unlink()

def restore():
    if not (BACKUP/'complete').is_file():raise RuntimeError('Не найдена резервная копия 0.8.')
    for dest in FILES.values():
        if (BACKUP/dest).is_file():replace(BACKUP/dest,BASE/dest)
        elif (BASE/dest).is_file():(BASE/dest).unlink()
    settings=BASE/'desktop.json'
    if settings.is_file():
        data=json.loads(settings.read_text(encoding='utf-8-sig'))
        if data.get('search_model')=='ddgs':data['search_model']='gemini-2.5-flash-lite'
        data.pop('search_081_migrated',None)
        tmp=settings.with_suffix('.rollback-tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');os.replace(tmp,settings)
    print('Версия 0.8 восстановлена. При следующем запуске прежний TTS будет скопирован в плагины.',flush=True)

def main():
    if not (DST/'internet_tools.py').is_file() or not (DST/'memory_store.py').is_file() or not (DST/'ui_libs').is_dir():raise RuntimeError('Сначала установите рабочую Сильфию 0.8.')
    if sys.argv[1:]==['--rollback']:restore();return
    for f in ('sylphia.py','avatar_bridge.py','sylphia_silero.py','voice_setup.py','plugin_tts_sylphia_silero.py','speech_patch.py','web05/smart_router.py','web05/controller.py','web05/voice_worker.py'):
        if not (BASE/f).is_file():raise RuntimeError('Не найден компонент: '+f)
    for f in FILES:
        if not (SRC/f).is_file():raise RuntimeError('Не распакован файл: '+f)
        if f.endswith('.py'):compile((SRC/f).read_text(encoding='utf-8'),f,'exec')
    if not (BACKUP/'complete').is_file():
        if BACKUP.exists():shutil.rmtree(BACKUP)
        BACKUP.mkdir()
        for f in FILES.values():
            if (BASE/f).is_file():replace(BASE/f,BACKUP/f)
        (BACKUP/'complete').write_text('ok',encoding='ascii')
    try:
        for src,dest in FILES.items():replace(SRC/src,BASE/dest)
    except Exception:restore();raise
    print('Сильфия 0.8.1 установлена. Модели, память, ключи и анимации сохранены.',flush=True)
if __name__=='__main__':main()
