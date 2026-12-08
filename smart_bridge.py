"""Extend the already installed avatar bridge for version 0.6 only."""
import os, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import avatar_bridge
from smart_router import attach
old_attach=avatar_bridge.attach
def both(core):
    old_attach(core)
    if os.environ.get('SYLPHIA_SMART_MODE','1')=='1':
        attach(core,avatar_bridge.event)
        print('[Сильфия] Умные команды включены. '+('Имя необязательно: реагирую на распознанную речь.' if os.environ.get('SYLPHIA_NAME_FREE','1')=='1' else 'Имя обязательно вне активного диалога.'),flush=True)
avatar_bridge.attach=both
if __name__=='__main__':
    try:sys.exit(avatar_bridge.main())
    except KeyboardInterrupt:pass
