# -*- coding: utf-8 -*-
"""Microphone -> Groq Whisper -> installed Irene core. Audio kept in RAM."""
import io
import math
import os
import re
import sys
import wave
import time
import threading
import unicodedata
import interrupt_runtime as rt
from collections import deque
from pathlib import Path
import queue
from datetime import date, timedelta
sys.path.insert(0,str(Path(__file__).resolve().parent / "web05"))
import planner

import numpy as np
import requests
import sounddevice as sd
import webrtcvad
from scipy.signal import resample_poly

FAST = os.environ.get('SYLPHIA_FAST_STT','1')=='1'
MODEL = 'whisper-large-v3-turbo' if FAST else 'whisper-large-v3'
URL = 'https://api.groq.com/openai/v1/audio/transcriptions'
from lexical_gate import speech_evidence
from owner_voice import Owner, samples16
BLOCK = 0.03

def end_pause(value):
    try:v=float(value)
    except (ValueError,TypeError):v=1.5
    return v if 0.9<=v<=2.5 else 1.5

END_PAUSE = end_pause(os.environ.get('SYLPHIA_END_PAUSE','1.5'))


def normalize(text):
    text = text.casefold().replace('ё', 'е')
    aliases = {'roblox studio':'роблокс студио', 'roblox':'роблокс', 'obsidian':'обсидиан',
               'amnezia vpn':'амнезия', 'amnezia':'амнезия', 'telegram':'телеграм',
               'zoom':'зум', 'valorant':'валорант', 'youtube':'ютуб', 'pinterest':'пинтерест',
               'chatgpt':'чат гпт', 'chat gpt':'чат гпт', 'twitch':'твич', 'lichess':'личес',
               'github':'гитхаб', 'sylphia':'сильфия', 'sylph':'сильф'}
    for old, new in aliases.items():
        text = re.sub(r'\b'+re.escape(old)+r'\b', new, text)
    return ' '.join(re.sub(r'[^\w\s-]', ' ', text).split())


def dispatch_text(text):
    if os.environ.get('SYLPHIA_SMART_MODE','1')!='1':return normalize(text)
    # Only normalize the wake word; retain English words, punctuation, case and numbers.
    return re.sub(r'^\s*((?:эй[ ,]+)?)(sylphia|sylph)(?=\b)',lambda m:m[1]+('сильфия' if m[2].lower()=='sylphia' else 'сильф'),text.strip(),flags=re.I)


def wav_bytes(frames, rate):
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b''.join(frames))
    return out.getvalue()


def transcribe(session, key, audio):
    r = session.post(URL, headers={'Authorization': 'Bearer '+key},
                     files={'file': ('speech.wav', audio, 'audio/wav')},
                     data={'model': MODEL, 'temperature':'0',
                           'response_format':'verbose_json'}, timeout=(8,30))
    print('[Groq] HTTP', r.status_code, flush=True)
    if r.status_code != 200:
        if r.status_code in (401,403):
            raise PermissionError('Проверьте Groq API-ключ и доступ к модели.')
        if r.status_code == 429:
            raise RuntimeError('Лимит Groq. Повторите позже или переключитесь на Vosk.')
        raise RuntimeError('Сервер Groq вернул HTTP '+str(r.status_code))
    data = r.json()
    return clean_transcript(data)


def caption_artifact(text):
    """Only reject standalone credits/outros, not commands about subtitles."""
    t=unicodedata.normalize('NFKC',text).casefold().replace('ё','е')
    t=' '.join(re.sub(r'[^\w\s]', ' ', t).split())
    if not t:return False
    # Known standalone credits, including создавАЛ (missed by 0.9.1).
    if re.fullmatch(r'(?:субтитры (?:создал[аи]?|создавал[аи]?|сделал[аи]?|делал[аи]?|подготовил[аи]?|подготовлены|созданы|от|автор|перевел[аи]?)|автор субтитров|редактор субтитров|subtitles (?:by|created by|made by|provided by)|captions (?:by|created by))(?: [\w]+){0,6}',t):return True
    return t in {'продолжение следует','спасибо за просмотр','спасибо что смотрели','до новых встреч на канале','thank you for watching','thanks for watching','to be continued','subscribe to the channel','подписывайтесь на канал'}


def metric(seg,key,default):
    try:
        v=float(seg.get(key,default))
        return v if math.isfinite(v) else default
    except (TypeError,ValueError):return default


def clean_transcript(data):
    text=str(data.get('text') or '').strip()
    if not re.search(r'[\w]',text) or caption_artifact(text):return ''
    if re.fullmatch(r'(?:[\[\(][^\]\)]+[\]\)]\s*[.!?]*)+',text):return ''
    segments=data.get('segments') or []
    if not isinstance(segments,list) or not segments:return ''
    if re.fullmatch(r'(?:(?:[аaэeуuоo]{2,}|[мm]{2,}|[хh][мm]+|[h][m]+|uh+|um+|hmm+)[.,!?\s-]*)+',text.casefold()) and not re.fullmatch(r'(?:да|нет|no|yes)',text.casefold().strip(' .!?')):return ''
    if not any(str(seg.get('text') or '').strip() for seg in segments):return ''
    # Reject the entire ambiguous utterance rather than drop words (e.g. a negation).
    for seg in segments:
        if not str(seg.get('text') or '').strip():continue
        ns=metric(seg,'no_speech_prob',1);lp=metric(seg,'avg_logprob',-10);cr=metric(seg,'compression_ratio',0)
        if caption_artifact(str(seg.get('text') or '')):return ''
        if ns>=0.50 or (ns>=0.22 and lp<-.55) or lp<-.90 or cr>2.6:return ''
    return text


class SpeechGate:
    """VAD plus adaptive noise floor; retain short speech and original pause."""
    def __init__(self, pause=END_PAUSE, rate=16000, mode=2, noise=None):
        self.pause=end_pause(pause);self.rate=rate;self.mode=mode
        self.vad=webrtcvad.Vad(mode)
        self.quiet_limit=math.ceil(self.pause/BLOCK)
        self.pre=deque(maxlen=15);self.recent=deque(maxlen=8)
        self.noise=deque(noise or (),maxlen=100);self.floor=0.0
        self.frames=[];self.on=False;self.quiet=self.voiced=0;self.flags=[]
    def is_speech(self,frame):
        x=np.frombuffer(frame,dtype='<i2')
        if not x.size:return False
        y=x.astype(np.float32);y-=y.mean()
        rms=float(np.sqrt(np.mean(y*y)))
        minimum,ratio={1:(65,1.8),2:(100,2.3),3:(150,2.8)}[self.mode]
        threshold=max(minimum,self.floor*ratio)
        rate=self.rate
        if rate not in (8000,16000,32000,48000):
            g=math.gcd(rate,16000);x=resample_poly(y,16000//g,rate//g)
            x=np.clip(x,-32768,32767).astype('<i2');rate=16000
        else:x=np.clip(y,-32768,32767).astype('<i2')
        n=rate*30//1000
        if len(x)<n:x=np.pad(x,(0,n-len(x)))
        hot=rms>=threshold and self.vad.is_speech(x[:n].tobytes(),rate)
        if not self.on and not hot:
            self.noise.append(rms)
            if len(self.noise)>=12:self.floor=float(np.percentile(self.noise,35))
        return hot
    def feed(self,frame):
        hot=self.is_speech(frame)
        if not self.on:
            self.pre.append((frame,hot));self.recent.append(hot)
            if sum(self.recent)>=5:
                self.on=True;self.frames=[f for f,_ in self.pre];self.flags=[h for _,h in self.pre];self.voiced=sum(self.flags)
            return None
        self.frames.append(frame);self.flags.append(hot);self.quiet=0 if hot else self.quiet+1;self.voiced+=int(hot)
        if self.quiet>=self.quiet_limit or len(self.frames)>=1500:
            trim=max(0,self.quiet-8);result=self.frames[:-trim] if trim else self.frames[:]
            flags=self.flags[:-trim] if trim else self.flags
            # Enough speech evidence, not a long mostly silent recording.
            valid=self.voiced>={1:8,2:9,3:11}[self.mode] and sum(flags)/max(1,len(flags))>=.15
            noise=list(self.noise);self.__init__(self.pause,self.rate,self.mode,noise)
            if len(noise)>=12:self.floor=float(np.percentile(noise,35))
            return result if valid else None
        return None


def main():
    key = os.environ.pop('SYLPHIA_GROQ_KEY','').strip()
    if not key:
        print('Ошибка: Groq API-ключ не задан. Запустите через Сильфию.'); return 1
    sys.path.insert(0,str(Path.cwd()))
    from vacore import VACore
    core=VACore();core.init_with_plugins();rt.install_audio(core)
    names=getattr(core,'voiceAssNames',[])
    if isinstance(names,str):names=names.split('|')
    try:
        local=rt.StopRecognizer(Path.cwd());print('[Стоп] Локальный распознаватель готов.',flush=True)
    except Exception as e:
        local=None;print('[Стоп] Vosk недоступен: '+type(e).__name__+'. Используй кнопку Стоп в окне.',flush=True)
    owner=None
    if os.environ.get('SYLPHIA_OWNER','0')=='1':
        try:owner=Owner(os.environ.get('SYLPHIA_OWNER_THRESHOLD','0.60'))
        except Exception as e:
            print('[Голос владельца] Ошибка: '+str(e)+'; фильтр не отключён автоматически.',flush=True);return 1
        print('[Голос владельца] Локальная проверка включена.',flush=True)
    asleep=threading.Event()
    def sleep_phrase(text):
        return normalize(text) in {'усни','спи','режим сна','сильфия усни','сильф усни','сильфия спи','усни сильфия','усни сильф'}
    def wake_phrase(text):
        return normalize(text) in {'проснись','пробудись','сильфия проснись','сильф проснись','проснись сильфия','проснись сильф','выход из сна'}
    def wake_local(frames):
        if local is None:return False
        st=local.rec.create_stream();x=samples16(frames,rate)
        st.accept_waveform(16000,np.concatenate([x,np.zeros(8000,dtype=np.float32)]));st.input_finished()
        while local.rec.is_ready(st):local.rec.decode_stream(st)
        return wake_phrase(local.rec.get_result(st))
    signal=os.environ.get('SYLPHIA_INTERRUPT_FILE','');signal=Path(signal) if signal else None
    info=sd.query_devices(kind='input');rate=int(info['default_samplerate']);blocksize=int(rate*BLOCK)
    print('[Groq] Модель:',MODEL,'| Микрофон:',info['name'],'|',rate,'Гц',flush=True)
    print('[Groq] Пауза окончания фразы: %.2f с'%END_PAUSE,flush=True)
    print('[Groq] Речь отправляется в облако; во время ответа команда стоп распознаётся локально.',flush=True)
    mode=int(os.environ.get('SYLPHIA_VAD_MODE','2'));mode=mode if mode in (1,2,3) else 2
    print('[Groq] WebRTC VAD: режим',mode,'| антигаллюцинации 0.9.3, без словаря-подсказки',flush=True)
    def new_gate(previous=None):
        g=SpeechGate(END_PAUSE,rate,mode,list(previous.noise) if previous else None)
        if previous:g.floor=previous.floor
        return g
    gate=new_gate();worker=None;token=None;was_busy=False;fatal=threading.Event()
    def clear_context():
        if callable(getattr(core,'context_clear',None)):core.context_clear()
        router=getattr(core,'_sylphia_router06',None)
        if router is not None:
            router.chat_until=0
            router.note_pending=None;router.note_until=0
    def cancel():
        if token is not None:token.set()
        print('[Стоп] Отмена текущей операции.',flush=True);rt.event('cancelling')
    def command(frames,t):
        rt.bind(t)
        try:
            accepted,reason=speech_evidence(frames,rate);rt.check()
            if not accepted:
                print('[Микрофон] Неречевая активность — пропуск ('+reason+').',flush=True);return
            if owner is not None and not owner.accepts(frames,rate):return
            rt.check()
            start=time.monotonic();print('[Groq] Распознаю фразу...',flush=True)
            text=transcribe(rt.http,key,wav_bytes(frames,rate));rt.check()
            print('[Время] STT: %.2f с'%(time.monotonic()-start),flush=True)
            if rt.stop_phrase(text,names):t.set();raise rt.Cancelled()
            if sleep_phrase(text):
                if local is None:core.say('Режим сна недоступен без локального Vosk.');return
                clear_context();asleep.set();print('[Сон] Сплю. Скажите «проснись».',flush=True);rt.event('sleep');return
            normalized=dispatch_text(text)
            if not normalized:print('[Groq] Шум или неуверенное распознавание — пропуск.',flush=True)
            if normalized:
                print('[Groq] Распознано:',text,flush=True)
                start=time.monotonic();core.run_input_str(normalized);rt.check()
                print('[Время] Обработка и голос: %.2f с'%(time.monotonic()-start),flush=True)
        except rt.Cancelled:pass
        except PermissionError as e:
            print('[Groq] Error:',e,flush=True);fatal.set()
        except Exception as e:
            if not t.is_set():
                print('[Groq] Error:',type(e).__name__,flush=True);rt.event('error')
        finally:
            if t.is_set():
                try:clear_context()
                except Exception:pass
                print('[Стоп] Готова к новой команде.',flush=True);rt.event('interrupted')
            rt.bind(None);rt.event('sleep' if asleep.is_set() else 'done')
    def timers(t):
        rt.bind(t)
        try:core._update_timers()
        except rt.Cancelled:pass
        except Exception as e:print('[Таймер] '+type(e).__name__,flush=True)
        finally:
            if t.is_set():
                try:clear_context()
                except Exception:pass
                rt.event('interrupted')
            rt.bind(None)
    reminders=queue.Queue(maxsize=100)
    def schedule_loop():
        events=[]; next_scan=0
        while not fatal.is_set():
            try:
                if time.monotonic()>=next_scan:
                    next_scan=time.monotonic()+15
                    events=[]
                    if os.environ.get('SYLPHIA_OBSIDIAN','1')=='1':
                        try:
                            root=planner.root()
                            events=[dict(e,vault=str(root)) for day in (date.today(),date.today()+timedelta(days=1)) for e in planner.daily(root,day)['events']]
                        except (OSError,ValueError):pass
                for message in planner.due(events):
                    print('[Планировщик] Напоминание: '+message,flush=True)
                    try:reminders.put_nowait(message)
                    except queue.Full:pass
            except Exception as e:print('[Планировщик] '+type(e).__name__,flush=True)
            fatal.wait(1)
    threading.Thread(target=schedule_loop,daemon=True).start()
    def announce(message,t):
        rt.bind(t)
        try:
            rt.event('processing');core.say(message);rt.check()
        except rt.Cancelled:rt.event('interrupted')
        except Exception as e:print('[Планировщик] Голос: '+type(e).__name__,flush=True)
        finally:rt.bind(None);rt.event('sleep' if asleep.is_set() else 'done')
    next_timer=time.monotonic()+.3;cooldown=0.0
    with sd.RawInputStream(samplerate=rate,channels=1,dtype='int16',blocksize=blocksize) as stream:
        print('Started! Please speak',flush=True)
        while not fatal.is_set():
            frame,overflow=stream.read(blocksize);frame=bytes(frame)
            busy=worker is not None and worker.is_alive()
            if signal and signal.exists():
                try:signal.unlink()
                except OSError:pass
                if busy:cancel()
                else:
                    gate=new_gate(gate);clear_context();rt.event('interrupted');continue
            if busy:
                if not was_busy and local:local.reset()
                was_busy=True
                if local and not token.is_set() and not overflow:
                    try:
                        if local.feed(frame,rate,names):cancel()
                    except Exception as e:
                        local=None;print('[Стоп] Vosk: '+type(e).__name__+'. Доступна кнопка Стоп.',flush=True)
                continue
            if was_busy:
                gate=new_gate(gate);was_busy=False
                if local:local.reset()
                cooldown=time.monotonic()+.65
                if asleep.is_set():rt.event('sleep')
                # Drop playback tail before listening again.
                continue
            if time.monotonic()<cooldown:continue
            if overflow:
                if gate.on:rt.event('done')
                gate=new_gate(gate);continue
            listening=gate.on
            frames=gate.feed(frame)
            if gate.on and not listening and not asleep.is_set():rt.event('listening')
            elif listening and not gate.on and frames is None:rt.event('sleep' if asleep.is_set() else 'done')
            if frames is not None and asleep.is_set():
                try:
                    if speech_evidence(frames,rate)[0] and (owner is None or owner.accepts(frames,rate)) and wake_local(frames):
                        asleep.clear();print('[Сон] Проснулась.',flush=True);rt.event('awake');gate=new_gate(gate)
                except Exception as e:print('[Сон] '+type(e).__name__,flush=True)
                continue
            if frames is not None:
                token=threading.Event();worker=threading.Thread(target=command,args=(frames,token),daemon=True);worker.start();was_busy=True
                if local:local.reset()
            elif not gate.on and time.monotonic()>=next_timer:
                # Timer callbacks may speak, so run them off the microphone thread too.
                next_timer=time.monotonic()+.3
                if not reminders.empty():
                    message=reminders.get_nowait();token=threading.Event();worker=threading.Thread(target=announce,args=(message,token),daemon=True);worker.start()
                elif any(x!=-1 for x in getattr(core,'timers',[])):
                    token=threading.Event();worker=threading.Thread(target=timers,args=(token,),daemon=True);worker.start()
    return 1 if fatal.is_set() else 0

if __name__=='__main__':
    try:sys.exit(main())
    except KeyboardInterrupt:pass
