"""Launch the original recognizer and emit avatar events without editing Irene core."""
import functools, runpy, sys, os, importlib.util
from pathlib import Path

def event(name):
    print('[SYLPHIA_AVATAR] '+name,flush=True)

def attach(core):
    old_input=core.run_input_str
    @functools.wraps(old_input)
    def input_wrapper(self, phrase, *args, **kwargs):
        names=self.voiceAssNames
        if isinstance(names,str): names=names.split('|')
        addressed=bool(getattr(self,'context',None)) or any(str(phrase or '').strip().casefold().split(' ',1)[0]==str(n).casefold() for n in names)
        if addressed: event('processing')
        try:
            result=old_input(self,phrase,*args,**kwargs)
            if addressed:
                words=str(phrase or '').casefold().split()
                greeting=any(w=='привет' for w in words) or 'доброе утро' in ' '.join(words)
                event('confused' if result is False else 'happy' if result is True and greeting else 'done')
            return result
        except Exception:
            event('error'); raise
    core.run_input_str=input_wrapper
    def wrap(name, direct=False):
        old=getattr(core,name,None)
        if not callable(old): return
        @functools.wraps(old)
        def playback(self,*args,**kwargs):
            # For file-based TTS (Silero), the play_wav hook covers actual playback,
            # rather than starting the speaking animation while synthesizing.
            if direct:
                engine=getattr(self,'ttsEngineId2' if name=='say2' else 'ttsEngineId','')
                try: active=self.ttss[engine][1] is not None and engine!='console'
                except (AttributeError,KeyError,IndexError,TypeError): active=False
            else: active=True
            if active: event('speaking')
            try: return old(self,*args,**kwargs)
            except Exception: event('error'); raise
            finally:
                if active: event('spoken')
        setattr(core,name,playback)
    wrap('play_wav'); wrap('play_voice_assistant_speech',True); wrap('say2',True)

def main():
    script=Path(sys.argv[1]).resolve(); sys.argv=[str(script),*sys.argv[2:]]
    sys.path.insert(0, str(Path.cwd())); sys.path.insert(0,str(script.parent))
    from vacore import VACore
    attach(VACore)
    if script.name=='runva_groq.py':
        spec=importlib.util.spec_from_file_location('sylphia_groq_runtime',script)
        module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        gate=getattr(module,'SpeechGate',None)
        if gate is not None:
            old=gate.feed
            @functools.wraps(old)
            def feed(self,frame):
                before=self.on; result=old(self,frame)
                if not before and self.on: event('listening')
                if before and not self.on: event('recognizing' if result is not None else 'done')
                return result
            gate.feed=feed
        return module.main()
    runpy.run_path(str(script),run_name='__main__')
    return 0

if __name__=='__main__':
    try: sys.exit(main())
    except KeyboardInterrupt: pass
