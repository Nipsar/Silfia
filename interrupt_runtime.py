"""Single-command cancellation, bounded HTTP workers, interruptible audio."""
import os, queue, re, subprocess, threading, time, wave, tempfile
from pathlib import Path
import requests

class Cancelled(BaseException):
    """Not caught by ordinary network/plugin error handlers."""

_local=threading.local()
_pool=queue.LifoQueue(maxsize=3)
for _ in range(3): _pool.put(requests.Session())

def bind(token): _local.token=token

def check():
    token=getattr(_local,'token',None)
    if token is not None and token.is_set(): raise Cancelled()

def wait(seconds):
    token=getattr(_local,'token',None)
    if token is None: time.sleep(seconds)
    elif token.wait(seconds): raise Cancelled()

def stop_phrase(text,names=()):
    words=re.findall(r'\w+',str(text).casefold().replace('ё','е'))
    known={'сильф','сильфия','сельфия','сельфи','ирина','sylph','sylphia','пожалуйста','эй'}
    known.update(str(n).casefold() for n in names)
    words=[w for w in words if w not in known]
    return bool(words) and all(w in ('стоп','stop') for w in words)

class Http:
    def request(self,method,url,**kwargs):
        check()
        if getattr(_local,'token',None) is None:
            return requests.request(method,url,**kwargs)
        deadline=time.monotonic()+5
        while True:
            check()
            if time.monotonic()>deadline:raise RuntimeError("Сеть ещё завершает предыдущие запросы. Попробуй снова.")
            try: session=_pool.get(timeout=.05);break
            except queue.Empty:continue
        result=queue.Queue(1)
        def work():
            try:result.put((True,session.request(method,url,**kwargs)))
            except BaseException as e:result.put((False,e))
            finally:_pool.put(session)
        threading.Thread(target=work,daemon=True).start()
        deadline=time.monotonic()+50
        while True:
            check()
            if time.monotonic()>deadline:raise requests.Timeout("Истекло время ожидания запроса")
            try:ok,value=result.get(timeout=.04);break
            except queue.Empty:continue
        check()
        if not ok:raise value
        return value
    def post(self,url,**kwargs):return self.request('POST',url,**kwargs)
    def get(self,url,**kwargs):return self.request('GET',url,**kwargs)
http=Http()

def search_process(args,query,timeout=30):
    check(); deadline=time.monotonic()+timeout
    p=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        data=query
        while True:
            check()
            if time.monotonic()>=deadline:raise subprocess.TimeoutExpired(args,timeout)
            try:out,err=p.communicate(input=data,timeout=.10);break
            except subprocess.TimeoutExpired:data=None
        check();return subprocess.CompletedProcess(args,p.returncode,out,err)
    finally:
        if p.poll() is None:p.kill();p.communicate()

def event(name): print('[SYLPHIA_AVATAR] '+name,flush=True)

def play_wav(filename):
    import sounddevice as sd
    check()
    with wave.open(str(filename),'rb') as w:
        if w.getsampwidth()!=2:raise ValueError('Ожидается PCM 16-bit WAV')
        rate=w.getframerate();block=max(1,int(rate*.025))
        stream=sd.RawOutputStream(samplerate=rate,channels=w.getnchannels(),dtype='int16',blocksize=block,latency='low')
        event('speaking')
        try:
            stream.start()
            while True:
                check(); data=w.readframes(block)
                if not data:break
                stream.write(data)
            check();stream.stop()
        finally:
            try:stream.abort()
            finally:stream.close();event('spoken')

def speech_chunks(text,limit=125):
    text=str(text).strip()
    # Keep decimals and dotted versions together. Each chunk can start playback immediately.
    sentences=re.split(r'(?<=[!?])\s+|(?<=\.)\s+(?=[А-ЯA-ZЁ])|\n+',text)
    for sentence in sentences:
        sentence=sentence.strip()
        while len(sentence)>limit:
            cut=sentence.rfind(' ',0,limit+1)
            if cut<1:cut=limit
            yield sentence[:cut].strip();sentence=sentence[cut:].strip()
        if sentence:yield sentence

def install_audio(core):
    original=core.play_voice_assistant_speech
    old_play=core.play_wav
    def play(filename,*a,**kw):
        check()
        # PCM Silero output is interruptible; other WAV formats keep old engine.
        try:
            with wave.open(str(filename),'rb') as w:pcm=w.getsampwidth()==2
        except (wave.Error,OSError):pcm=False
        return play_wav(filename) if pcm else old_play(filename,*a,**kw)
    core.play_wav=play
    def speak(text):
        check(); engine=str(getattr(core,'ttsEngineId',''))
        m=re.match(r'sylphia_silero_(baya|kseniya|xenia)(?:_|$)',engine)
        if not m or getattr(core,'remoteTTS','none')!='none':return original(text)
        from sylphia_silero import prepare, fallback_en, english_path, load_model, RATE
        import numpy as np
        import torch
        core.lastSay=text
        # Normalize the complete text once, before splitting; preserve English runs and numbers.
        project=Path.cwd();runs=prepare(text) or [('ru','Ответ есть в журнале.')]
        for lang,part in runs:
            voice=m.group(1)
            if lang=='en':
                if english_path(project).is_file():
                    voice=os.environ.get('SYLPHIA_EN_VOICE','en_0')
                    if not re.fullmatch(r'en_(?:[0-9]|[1-9][0-9]|10[0-9]|11[0-7])',voice):voice='en_0'
                else:lang='ru';part=fallback_en(part)
            check();model=load_model(project,lang)
            for segment in speech_chunks(part):
                check()
                with torch.inference_mode():audio=model.apply_tts(text=segment,speaker=voice,sample_rate=RATE)
                check();samples=audio.detach().cpu().numpy().reshape(-1)
                if not samples.size or not np.isfinite(samples).all():raise ValueError('Некорректный звук Silero')
                fd,name=tempfile.mkstemp(suffix='.wav');os.close(fd)
                try:
                    with wave.open(name,'wb') as wav:
                        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(RATE)
                        wav.writeframes((np.clip(samples,-1,1)*32767).astype('<i2').tobytes())
                    check();play_wav(name)
                finally:
                    try:os.unlink(name)
                    except OSError:pass
    core.play_voice_assistant_speech=speak
    if callable(getattr(core,'say2',None)):
        old2=core.say2
        def say2(text):
            check()
            if getattr(core,'ttsEngineId2',None)==getattr(core,'ttsEngineId',None):return speak(text)
            return old2(text)
        core.say2=say2
    if callable(getattr(core,'call_ext_func_phrase',None)):
        old_call=core.call_ext_func_phrase
        def call(*a,**kw):check();return old_call(*a,**kw)
        core.call_ext_func_phrase=call

class StopRecognizer:
    def __init__(self,project):
        import sherpa_onnx
        base=Path(project)/'model-vosk-sherpa'
        self.rec=sherpa_onnx.OnlineRecognizer.from_transducer(tokens=str(base/'lang/tokens.txt'),encoder=str(base/'am-onnx/encoder.onnx'),decoder=str(base/'am-onnx/decoder.onnx'),joiner=str(base/'am-onnx/joiner.onnx'),num_threads=1,sample_rate=16000,feature_dim=80,enable_endpoint_detection=True,rule1_min_trailing_silence=.65,rule2_min_trailing_silence=.32,rule3_min_utterance_length=5.,decoding_method='greedy_search',provider='cpu')
        self.reset()
    def reset(self):self.stream=self.rec.create_stream()
    def feed(self,frame,rate,names):
        import numpy as np
        self.stream.accept_waveform(rate,np.frombuffer(frame,dtype='<i2').astype(np.float32)/32768.)
        while self.rec.is_ready(self.stream):self.rec.decode_stream(self.stream)
        if self.rec.is_endpoint(self.stream):
            text=self.rec.get_result(self.stream);self.reset()
            return stop_phrase(text,names)
        return False
