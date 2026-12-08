"""Small 0.9.1 -> 0.9.2 fix; preserve all user data and installed models."""
import os,sys,shutil
from pathlib import Path
SRC=Path(__file__).resolve().parent
BASE=Path(os.environ['LOCALAPPDATA'])/'SylphiaDesktop'
BACKUP=BASE/'backup_before_092'
FILES={'runva_groq.py':'runva_groq.py','controller.py':'web05/controller.py','web/index.html':'web05/web/index.html','web/planner.html':'web05/web/planner.html'}
def replace(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    tmp=dst.with_name(dst.name+'.update-tmp')
    try:shutil.copy2(src,tmp);os.replace(tmp,dst)
    finally:
        if tmp.exists():tmp.unlink()
def restore():
    if not (BACKUP/'complete').is_file():raise RuntimeError('Не найдена резервная копия 0.9.1.')
    for dest in FILES.values():
        if not (BACKUP/dest).is_file():raise RuntimeError('Резервная копия неполная.')
    for dest in FILES.values():replace(BACKUP/dest,BASE/dest)
    print('Версия 0.9.1 восстановлена.',flush=True)
def main():
    if sys.argv[1:]==['--rollback']:restore();return
    html=BASE/'web05/web/index.html'
    if not html.is_file() or not any(x in html.read_text(encoding='utf-8') for x in ('DESKTOP / 0.9.1<','DESKTOP / 0.9.2<')):raise RuntimeError('Сначала установите Сильфию 0.9.1.')
    for src,dest in FILES.items():
        if not (BASE/dest).is_file() or not (SRC/src).is_file():raise RuntimeError('Не найден файл: '+dest)
        if src.endswith('.py'):compile((SRC/src).read_text(encoding='utf-8'),src,'exec')
    import webrtcvad
    if not (BACKUP/'complete').is_file():
        if BACKUP.exists():shutil.rmtree(BACKUP)
        BACKUP.mkdir()
        for dest in FILES.values():replace(BASE/dest,BACKUP/dest)
        (BACKUP/'complete').write_text('ok',encoding='ascii')
    try:
        for src,dest in FILES.items():replace(SRC/src,BASE/dest)
    except Exception:restore();raise
    print('Сильфия 0.9.2 установлена. Настройки, ключи, память и модели сохранены.',flush=True)
if __name__=='__main__':main()
