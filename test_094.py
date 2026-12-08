import os,sys,tempfile,unittest,types,ast
from pathlib import Path
from unittest.mock import patch
import numpy as np
import owner_voice as ov

class Tests(unittest.TestCase):
    def test_score(self):
        refs=np.array([[1.,0,0],[.9,.1,0],[.95,-.05,0]])
        self.assertGreater(ov.score([1,0,0],refs),.99)
        self.assertLess(ov.score([0,1,0],refs),.1)
    def test_normalization(self):
        np.testing.assert_allclose(ov.unit([3,4]),[.6,.8]);
        for v in ([0,0],[float('nan')],[]):
            with self.assertRaises(ValueError):ov.unit(v)
    def test_threshold(self):
        self.assertEqual(ov.threshold('0.60'),.6)
        for v in [0,.9,'nan','inf']:
            with self.assertRaises(ValueError):ov.threshold(v)
    def test_resample(self):
        for rate in [16000,44100,48000]:
            self.assertEqual(len(ov.samples16([np.zeros(rate,dtype='<i2').tobytes()],rate)),16000)
    def test_silence(self):
        a,d=ov.voiced_audio(np.zeros(32000,dtype=np.float32));self.assertEqual(d,0);self.assertEqual(len(a),0)
    def test_profile(self):
        store={}; fake=types.SimpleNamespace(save_key=lambda p,k:store.update(data=k),load_key=lambda p:store['data'])
        with patch.dict(sys.modules,secure_key=fake):
            ov.save_profile([[1,0],[1,.1],[1,-.1]])
            self.assertEqual(ov.load_profile().shape,(3,2))
            with self.assertRaises(ValueError):ov.save_profile([[1,0],[0,1],[-1,0]])
    def test_acceptance(self):
        fake=types.SimpleNamespace(embedding=lambda a:np.array([1.,0]))
        with patch.object(ov,'Extractor',return_value=fake),patch.object(ov,'load_profile',return_value=np.array([[1.,0]]*3)):
            obj=ov.Owner(.6); self.assertTrue(obj.accepts([b'\0\0']*100,16000));fake.embedding=lambda a:np.array([0.,1]);self.assertFalse(obj.accepts([b'\0\0'],16000));fake.embedding=lambda a:None;self.assertFalse(obj.accepts([b'\0\0'],16000))
    def test_update_and_rollback(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,LOCALAPPDATA=d),patch.dict(sys.modules,sherpa_onnx=types.ModuleType('sherpa_onnx'),sounddevice=types.ModuleType('sounddevice')):
            import install_094 as ins
            base=ins.BASE;old={}
            for src,dest in ins.FILES.items():
                if src in ('lexical_gate.py','owner_voice.py'):continue
                p=base/dest;p.parent.mkdir(parents=True,exist_ok=True);data='DESKTOP / 0.9.3<' if src=='web/index.html' else 'old';p.write_text(data);old[dest]=data
            keep=base/'settings.json';keep.write_text('keep')
            with patch.object(sys,'argv',['install']):ins.main();ins.main()
            self.assertTrue((base/'owner_voice.py').is_file());self.assertIn('0.9.4',(base/'web05/web/index.html').read_text());ins.restore()
            self.assertFalse((base/'owner_voice.py').exists());self.assertEqual(keep.read_text(),'keep')
            for dest,data in old.items():self.assertEqual((base/dest).read_text(),data)
    def test_commands_and_gate_order(self):
        s=Path('runva_groq.py').read_text();t=ast.parse(s); f={n.name:n for n in ast.walk(t) if isinstance(n,ast.FunctionDef)}
        ns={'normalize':lambda t:t.lower().strip()}; exec(compile(ast.Module(body=[f['sleep_phrase'],f['wake_phrase']],type_ignores=[]),'phrases','exec'),ns)
        self.assertTrue(ns['sleep_phrase']('усни'));self.assertFalse(ns['sleep_phrase']('как уснуть'));self.assertTrue(ns['wake_phrase']('проснись сильфия'))
        c=ast.get_source_segment(s,f['command']);self.assertLess(c.index('owner.accepts'),c.index('text=transcribe'));self.assertIn('if frames is not None and asleep.is_set():',s)
if __name__=='__main__':unittest.main()
