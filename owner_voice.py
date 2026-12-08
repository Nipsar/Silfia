"""Local speaker verification. Not authentication or anti-spoofing."""
import os, json, math, hashlib, time, sys, queue
from pathlib import Path
import numpy as np
from scipy.signal import resample_poly

BASE=Path(__file__).resolve().parent
MODEL_NAME='3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx'
MODEL=BASE/'speaker_models'/MODEL_NAME
PROFILE=BASE/'owner_voice.dpapi'
URL='https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/'+MODEL_NAME
DIGEST='aa3cfc16963a10586a9393f5035d6d6b57e98d358b347f80c2a30bf4f00ceba2'
SIZE=28281164

def log(s):print('[Голос владельца] '+s,flush=True)
def unit(x):
    x=np.asarray(x,dtype=np.float32).reshape(-1); n=np.linalg.norm(x)
    if not x.size or not np.isfinite(x).all() or n<1e-8:raise ValueError('Некорректный голосовой вектор')
    return x/n

def threshold(v):
    v=float(v)
    if not .35<=v<=.80:raise ValueError('Порог должен быть от 0.35 до 0.80')
    return v

def model_ready():return MODEL.is_file() and MODEL.stat().st_size==SIZE

def install():
    import requests
    if model_ready() and hashlib.sha256(MODEL.read_bytes()).hexdigest()==DIGEST:log('Модель уже установлена');return
    MODEL.parent.mkdir(parents=True,exist_ok=True); tmp=MODEL.with_suffix('.part'); h=hashlib.sha256(); n=0
    try:
        with requests.get(URL,stream=True,timeout=(15,40)) as r:
            r.raise_for_status()
            with tmp.open('wb') as f:
                for chunk in r.iter_content(256*1024):
                    if not chunk:continue
                    n+=len(chunk)
                    if n>SIZE:raise ValueError('Размер модели не совпадает')
                    h.update(chunk);f.write(chunk)
                    if n%(2*1024*1024)==0:log(f'Загрузка {n*100//SIZE}%')
        if n!=SIZE or h.hexdigest()!=DIGEST:raise ValueError('Контрольная сумма модели не совпадает')
        os.replace(tmp,MODEL)
    finally:tmp.unlink(missing_ok=True)
    log('Модель установлена')

def samples16(frames,rate):
    if isinstance(frames,np.ndarray):
        x=np.asarray(frames,dtype=np.float32).reshape(-1)
    else:
        x=np.frombuffer(b''.join(frames),dtype='<i2').astype(np.float32)/32768
    if rate!=16000:
        g=math.gcd(int(rate),16000);x=resample_poly(x,16000//g,int(rate)//g)
    return np.ascontiguousarray(x,dtype=np.float32)

def input_devices():
    import sounddevice as sd
    devices=sd.query_devices()
    default=sd.default.device[0]
    out=[]
    for i,d in enumerate(devices):
        if int(d.get('max_input_channels',0))>0:
            out.append({'index':i,'name':str(d.get('name','Микрофон')),'rate':int(d.get('default_samplerate',16000)),'channels':int(d.get('max_input_channels',1)),'default':i==default})
    return out

def _resolve_input(device=None):
    import sounddevice as sd
    devices=input_devices()
    if not devices:raise RuntimeError('Windows не обнаружила ни одного устройства записи. Проверьте микрофон и разрешение доступа к нему.')
    if device is None or str(device).lower() in ('','default','none'):
        d=next((x for x in devices if x['default']),devices[0]); index=d['index']
    else:
        try:index=int(device)
        except (TypeError,ValueError):raise RuntimeError('Некорректный номер микрофона.')
        d=next((x for x in devices if x['index']==index),None)
        if d is None:raise RuntimeError('Выбранный микрофон больше недоступен. Выберите устройство заново.')
    rates=[]
    for r in (d['rate'],48000,44100,32000,16000,22050):
        r=int(r)
        if r>0 and r not in rates:
            try:sd.check_input_settings(device=index,channels=1,dtype='float32',samplerate=r);rates.append(r)
            except Exception:pass
    if not rates:raise RuntimeError('Выбранный микрофон не поддерживает подходящий формат записи. Выберите другое устройство Windows.')
    return index,d,rates[0]

def capture_audio(seconds,device=None,countdown=False):
    import sounddevice as sd
    index,info,rate=_resolve_input(device)
    q=queue.Queue(); callback_errors=[]
    def callback(indata,frames,time_info,status):
        if status:callback_errors.append(str(status))
        try:q.put_nowait(indata[:,0].copy())
        except Exception:pass
    log(f"Микрофон: {info['name']} | устройство {index} | {rate} Гц")
    chunks=[]
    try:
        with sd.InputStream(device=index,samplerate=rate,channels=1,dtype='float32',blocksize=0,callback=callback):
            if countdown:
                for t in (3,2,1):
                    log(f'Начало записи через {t}…')
                    until=time.monotonic()+1
                    while time.monotonic()<until:
                        try:q.get(timeout=.1)
                        except queue.Empty:pass
            while True:
                try:q.get_nowait()
                except queue.Empty:break
            log(f'ГОВОРИТЕ — запись {seconds} секунд')
            deadline=time.monotonic()+float(seconds); collected=0; last_report=0
            while time.monotonic()<deadline and collected<int(rate*seconds):
                try:chunk=q.get(timeout=1.0)
                except queue.Empty:continue
                chunks.append(chunk);collected+=len(chunk)
                elapsed=collected/rate
                if elapsed-last_report>=2:
                    x=np.concatenate(chunks)
                    level=float(np.sqrt(np.mean(x*x))) if x.size else 0.0
                    log(f'Уровень микрофона: {level:.4f} | записано {elapsed:.1f}/{seconds} с')
                    last_report=elapsed
    except Exception as e:
        raise RuntimeError(f"Не удалось открыть микрофон «{info['name']}»: {e}. Проверьте разрешение Windows для классических приложений и закройте программы, занявшие микрофон.") from e
    if not chunks:raise RuntimeError('Микрофон не передал аудиоданные. Проверьте устройство ввода Windows.')
    if collected < int(rate*seconds*.80):raise RuntimeError(f'Запись прервалась раньше времени: получено {collected/rate:.1f} из {seconds} секунд. Проверьте загрузку системы и подключение микрофона.')
    x=np.concatenate(chunks).astype(np.float32,copy=False)
    if callback_errors:log('Предупреждение аудиодрайвера: '+callback_errors[-1])
    rms=float(np.sqrt(np.mean(x*x)));peak=float(np.percentile(np.abs(x),99.5))
    log(f'Запись завершена | RMS {rms:.5f} | пик {peak:.3f}')
    if rms<.0007 or peak<.003:
        raise RuntimeError('Сигнал почти отсутствует. Выбран не тот микрофон или слишком низкая громкость ввода. Выберите другое устройство и проверьте уровень в Windows.')
    if peak>.995:log('Предупреждение: звук перегружен. Уменьшите усиление микрофона в Windows.')
    return x,rate,info

def test_microphone(device=None):
    x,rate,info=capture_audio(5,device,countdown=True)
    x16=samples16(x,rate);_,voiced=voiced_audio(x16,energy_floor=.001)
    if voiced<.3:
        log(f"Устройство «{info['name']}» передаёт звук, но речь не обнаружена VAD (голосовых кадров {voiced:.1f} с). Проверьте, что говорили во время отсчёта.")
    else:
        log(f"Микрофон работает: обнаружено около {voiced:.1f} с голосовой активности.")

def voiced_audio(x,energy_floor=.003):
    import webrtcvad
    vad=webrtcvad.Vad(2); frames=[]; first=None;last=None
    for i in range(0,len(x)-479,480):
        f=x[i:i+480];pcm=(np.clip(f,-1,.999969)*32768).astype('<i2')
        if np.sqrt(np.mean(f*f))>float(energy_floor) and vad.is_speech(pcm.tobytes(),16000):
            frames.append(i);first=i if first is None else first;last=i+480
    if first is None:return x[:0],0
    return x[max(0,first-1600):min(len(x),last+1600)],len(frames)*.03

class Extractor:
    def __init__(self):
        import sherpa_onnx
        if not model_ready():raise ValueError('Сначала установите модель голоса владельца')
        if hashlib.sha256(MODEL.read_bytes()).hexdigest()!=DIGEST:raise ValueError('Контрольная сумма модели не совпадает. Переустановите модель.')
        cfg=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(MODEL),num_threads=2,debug=False,provider='cpu')
        if not cfg.validate():raise ValueError('Модель не поддерживается установленным Sherpa-ONNX')
        self.impl=sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
    def embedding(self,x,minimum=.45,energy_floor=.003):
        x,duration=voiced_audio(x,energy_floor=energy_floor)
        if duration<minimum:return None
        s=self.impl.create_stream();s.accept_waveform(16000,np.ascontiguousarray(x,dtype=np.float32));s.input_finished()
        if not self.impl.is_ready(s):return None
        return unit(self.impl.compute(s))

def save_profile(vectors):
    from secure_key import save_key
    vectors=[unit(v) for v in vectors]
    if len(vectors)!=3:raise ValueError('Нужно три образца')
    if min(float(a@b) for i,a in enumerate(vectors) for b in vectors[i+1:])<.40:raise ValueError('Образцы сильно различаются. Запишите их заново в тихой комнате.')
    save_key(PROFILE,json.dumps({'model':MODEL_NAME,'vectors':[v.tolist() for v in vectors]}))

def load_profile():
    from secure_key import load_key
    d=json.loads(load_key(PROFILE))
    if d['model']!=MODEL_NAME or len(d['vectors'])!=3:raise ValueError('Некорректный профиль')
    return np.stack([unit(v) for v in d['vectors']])

def score(v,refs):
    # Compare with averaged reference; individual samples aren't enough to accept.
    return float(unit(v)@unit(np.mean(refs,axis=0)))

class Owner:
    def __init__(self,limit=.60):
        self.limit=threshold(limit); self.refs=load_profile(); self.extractor=Extractor()
    def accepts(self,frames,rate):
        v=self.extractor.embedding(samples16(frames,rate))
        if v is None:log('Недостаточно речи — пропуск');return False
        s=score(v,self.refs); ok=s>=self.limit
        log(('Принят' if ok else 'Отклонён')+f' | сходство {s:.2f} / {self.limit:.2f}')
        return ok

def enroll():
    device=os.environ.get('SYLPHIA_OWNER_DEVICE','default')
    ext=Extractor(); vectors=[]
    prompts=['Сегодня я планирую заниматься своими делами и изучать новые технологии.', 'Открой мои заметки, покажи расписание и расскажи, какая сегодня погода.', 'Hello, my name is Sylphia. I am testing my voice. Сегодня хороший день.']
    for i,p in enumerate(prompts,1):
        log(f'Образец {i}/3. Прочитайте фразу обычным голосом: {p}')
        raw,rate,info=capture_audio(8,device,countdown=True)
        x=samples16(raw,rate)
        voiced,duration=voiced_audio(x,energy_floor=.001)
        log(f'Обнаружено голосовой активности: {duration:.1f} с')
        if duration<1.0:
            raise RuntimeError(f'В образце {i} почти не обнаружена речь. Убедитесь, что выбрали нужный микрофон, дождитесь «ГОВОРИТЕ» и произнесите фразу в течение восьми секунд.')
        v=ext.embedding(x,minimum=1.0,energy_floor=.001)
        if v is None:raise RuntimeError(f'Не удалось получить голосовой отпечаток из образца {i}. Попробуйте говорить чуть громче и ближе к микрофону.')
        vectors.append(v);log(f'Образец {i}/3 принят.')
    save_profile(vectors);log('Профиль сохранён и защищён Windows DPAPI. Исходный звук не сохранялся.')

if __name__=='__main__':
    try:
        action=sys.argv[1]
        if action=='install':install();Extractor();log('Проверка модели прошла')
        elif action=='test':test_microphone(os.environ.get('SYLPHIA_OWNER_DEVICE','default'))
        elif action=='enroll':enroll()
        else:raise ValueError('Неизвестная операция')
    except Exception as e:log('Ошибка: '+str(e));sys.exit(1)
