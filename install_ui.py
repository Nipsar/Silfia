"""Install only the new UI into a separate folder; leave version 0.4 untouched."""
import os, sys, subprocess, shutil
from pathlib import Path
src=Path(__file__).resolve().parent
base=Path(os.environ['LOCALAPPDATA'])/'SylphiaDesktop'
for f in ('sylphia.py','avatar_bridge.py','avatar_player.py','secure_key.py','speech_patch.py','runva_groq.py','voice_setup.py','sylphia_silero.py','plugin_tts_sylphia_silero.py'):
    if not (base/f).is_file():raise RuntimeError('Не найдена рабочая версия 0.4: '+f)
dst=base/'web05'; dst.mkdir(exist_ok=True)
for f in ('controller.py','Launch.vbs','voice_worker.py'):
    shutil.copy2(src/f,dst/f)
shutil.copytree(src/'web',dst/'web',dirs_exist_ok=True)
libs=dst/'ui_libs'
print('Установка библиотек нового интерфейса. Ядро и модели не изменяются.',flush=True)
subprocess.check_call([sys.executable,'-m','pip','install','--target',str(libs),'--upgrade','pywebview==5.4','pystray==0.19.5','Pillow>=10,<13'])
subprocess.check_call([sys.executable,'-c',"import sys; sys.path.insert(0,sys.argv[1]); import webview, pystray, PIL; print('UI libraries OK')",str(libs)])
print('Установка завершена.',flush=True)
