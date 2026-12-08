import os,sys,tempfile,types,unittest,subprocess,wave
from pathlib import Path
from unittest.mock import patch,Mock
import internet_tools as net
import sylphia_silero as tts
import smart_router as sr
from memory_store import Memory

class Resp:
    def __init__(self,data,status=200):self.data=data;self.status_code=status
    def json(self):return self.data
class Core:
    voiceAssNames=['сильфия'];context=None;logPolicy='all';commands={};lastSay=''
    def __init__(self):self.spoken=[]
    def say(self,text):self.spoken.append(text)
    def plugin_options(self,name):return {'apiKey':'test-key','model':'gemini-3.1-flash-lite'}
class Tests(unittest.TestCase):
    def test_numbers(self):
        for a,b in [('56','пятьдесят шесть'),('2026','две тысячи двадцать шесть'),('100 000 рублей','сто тысяч рублей'),('−12,5','минус двенадцать запятая пять'),('0','ноль'),('007','ноль ноль семь'),('7 * 8 = 56','семь умножить на восемь равно пятьдесят шесть'),('5°C','пять градусов Цельсия')]:self.assertEqual(tts.prepare(a)[0][1],b)
    def test_mixed(self):self.assertEqual(tts.prepare('Привет! Hello world! 42.'),[('ru','Привет!'),('en','Hello world! forty two.')])
    def test_english(self):self.assertEqual(tts.prepare('I have 123 apples.'),[('en','I have one hundred twenty three apples.')])
    def test_no_latin_dropped(self):self.assertIn('пайтон',tts.fallback_en('Python'))
    def test_speech_cleanup(self):
        from speech_patch import sylphia_spoken_text
        self.assertIn('умножить',sylphia_spoken_text('7 * 8 = 56'))
    def test_intent(self):
        self.assertEqual(net.intent('какая погода в Перми'),'weather');self.assertEqual(net.intent('найди новости'),'search');self.assertIsNone(net.intent('как дела сегодня'));self.assertIsNone(net.intent('температура кипения воды'))
    def test_weather(self):
        s=Mock();s.get.side_effect=[Resp({'results':[{'name':'Пермь','admin1':'Пермский край','latitude':58,'longitude':56}]}),Resp({'current':{'weather_code':3,'temperature_2m':-5.5,'apparent_temperature':-8,'wind_speed_10m':11,'time':'2026-11-27T10:00'}})]
        reply,sources=net.weather('погода в Перми',s);self.assertIn('-5.5',reply);self.assertIn('Пермь',reply);self.assertEqual(len(sources),1);self.assertEqual(s.get.call_count,2)
    def test_tomorrow(self):
        s=Mock();s.get.side_effect=[Resp({'results':[{'name':'Краснокамск','latitude':58,'longitude':55}]}),Resp({'daily':{'weather_code':[0,71],'temperature_2m_min':[0,-8],'temperature_2m_max':[4,-2]}})]
        r,_=net.weather('погода завтра в Краснокамске',s);self.assertIn('Завтра: снег',r);self.assertIn('-8',r)
    def test_ambiguous(self):
        s=Mock();s.get.return_value=Resp({'results':[{'name':'Пермь','population':200},{'name':'Пермь','population':100}]});self.assertIn('Уточни',net.weather('погода в Перми',s)[0]);self.assertEqual(s.get.call_count,1)
    def test_search(self):
        s=Mock();s.post.return_value=Resp({'candidates':[{'content':{'parts':[{'text':'thought','thought':True},{'text':'Ответ'}]},'groundingMetadata':{'groundingChunks':[{'web':{'uri':'https://example.org','title':'Источник'}},{'web':{'uri':'file:///bad','title':'bad'}}]}}]});reply,src=net.grounded_search(Core(),'найди новости',s);self.assertEqual(reply,'Ответ');self.assertEqual(src,[('Источник','https://example.org')]);self.assertEqual(s.post.call_args.kwargs['json']['tools'],[{'google_search':{}}]);self.assertFalse(s.post.call_args.kwargs['allow_redirects'])
    def test_no_grounding(self):
        s=Mock();s.post.return_value=Resp({'candidates':[{'content':{'parts':[{'text':'Ответ'}]}}]});self.assertRaises(RuntimeError,net.grounded_search,Core(),'найди новости',s)
    def test_quota(self):
        s=Mock();s.post.return_value=Resp({},429);self.assertRaisesRegex(RuntimeError,'Лимит',net.grounded_search,Core(),'найди новости',s)
    def test_route(self):
        with tempfile.TemporaryDirectory() as d,patch.object(net,'weather',return_value=('Температура -5.',[('Open-Meteo','https://open-meteo.com/')])) as w:
            core=Core();router=sr.Router(core,lambda *a:False,lambda *a:None);router.memory=Memory(Path(d)/'memory.sqlite');router.route('Сильфия, какая погода в Перми');w.assert_called_once();self.assertIn('-5',core.spoken[-1]);self.assertEqual(len(router.memory.turns()),1)
    def test_disabled(self):
        with patch.dict(os.environ,{'SYLPHIA_INTERNET':'0'}),patch.object(net,'grounded_search') as s:
            c=Core();r=sr.Router(c,lambda *a:False,lambda *a:None);r.route('Сильфия, найди новости');s.assert_not_called();self.assertIn('отключён',c.spoken[-1])
    def test_synthesis(self):
        import numpy as np
        class Audio:
            def detach(self):return self
            def cpu(self):return self
            def numpy(self):return np.ones(100)*.1
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);tts.english_path(p).parent.mkdir(parents=True);tts.english_path(p).touch();calls=[]
            def apply(**kw):calls.append(kw);return Audio()
            from contextlib import nullcontext
            with patch.object(tts,'load_model',return_value=types.SimpleNamespace(apply_tts=apply)),patch.dict(sys.modules,{'torch':types.SimpleNamespace(inference_mode=nullcontext)}):tts.synthesize(p,'Привет 42. Hello!', 'baya',p/'a.wav')
            self.assertEqual([x['speaker'] for x in calls],['baya','en_0']);self.assertIn('сорок два',calls[0]['text'])
            with wave.open(str(p/'a.wav')) as w:self.assertEqual(w.getframerate(),24000);self.assertGreater(w.getnframes(),200)
    def test_install(self):
        import install_08 as inst
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)/'SylphiaDesktop';dst=base/'web05';(dst/'ui_libs').mkdir(parents=True);(dst/'memory_store.py').write_text('old');
            for f in ['sylphia.py','avatar_bridge.py',*inst.FILES.values()]:
                if f=='web05/internet_tools.py':continue
                path=base/f;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('old')
            env={**os.environ,'LOCALAPPDATA':d};cmd=[sys.executable,str(Path(__file__).parent/'install_08.py')]
            for args in ([],[],['--rollback']):subprocess.run(cmd+args,env=env,check=True,capture_output=True)
            self.assertEqual((base/'sylphia_silero.py').read_text(),'old');self.assertFalse((dst/'internet_tools.py').exists());self.assertEqual((dst/'memory_store.py').read_text(),'old')
if __name__=='__main__':unittest.main()
