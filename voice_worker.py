import sys, subprocess, importlib.util, runpy
from pathlib import Path
base=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(base))
if sys.argv[1]=='install_search':
    import shutil,tempfile,os
    dest=Path(__file__).resolve().parent/'search_libs'
    with tempfile.TemporaryDirectory(dir=str(dest.parent)) as d:
        target=Path(d)/'packages'
        print('[Интернет] Установка независимого поискового модуля...',flush=True)
        subprocess.check_call([sys.executable,'-m','pip','install','--target',str(target),'ddgs==9.14.4'])
        subprocess.check_call([sys.executable,'-c', 'import sys;sys.path.insert(0,sys.argv[1]);from ddgs import DDGS;print("DDGS OK")',str(target)])
        old=dest.with_name('search_libs.old')
        if old.exists():shutil.rmtree(old)
        if dest.exists():os.replace(dest,old)
        try:os.replace(target,dest)
        except Exception:
            if old.exists():os.replace(old,dest)
            raise
        if old.exists():shutil.rmtree(old)
    print('[Интернет] Поисковый модуль установлен. Можно запускать помощника.',flush=True)
    sys.exit(0)

if sys.argv[1] in ('install','install_english') and importlib.util.find_spec('scipy') is None:
    subprocess.check_call([sys.executable,'-m','pip','install','scipy'])
sys.argv[0]=str(base/'voice_setup.py')
runpy.run_path(sys.argv[0],run_name='__main__')
