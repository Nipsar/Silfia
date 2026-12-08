import sys, types, tempfile, os, unittest, subprocess, pathlib, json
from unittest.mock import patch
sys.modules['speech_patch']=types.SimpleNamespace(sylphia_spoken_text=lambda x:x)
import smart_router as sr
from memory_store import Memory
class Core:
    voiceAssNames=['сильфия'];context=None;logPolicy='all';lastSay=''
    commands={'открой|запусти':'open','закрой':'close'}
    plugin_commands={'plugin_app_control':list(commands)}
    def __init__(self):self.calls=[];self.spoken=[]
    def say(self,text):self.spoken.append(text)
    def call_ext_func_phrase(self,target,handler):self.calls.append((handler,target))
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.core=Core();self.router=sr.Router(self.core,lambda *a:False,lambda x:None);self.router.memory=Memory(pathlib.Path(self.tmp.name)/'db.sqlite')
        self.cat=({'телеграм'},{'личез','ютуб'},{'телеграм':'телеграм','шахматы':'личез','ютуб':'ютуб'})
        p=patch.object(sr,'catalog',return_value=self.cat);p.start();self.addCleanup(p.stop)
    def route(self,s):self.router.route('Сильфия, '+s)
    def test_close(self):self.route('закрой телеграм');self.assertEqual(self.core.calls,[('close','телеграм')])
    def test_multiple(self):self.route('открой телеграм и ютуб');self.assertEqual(len(self.core.calls),2)
    def test_ai_open(self):
        with patch.object(sr,'ask',return_value={'reply':'','actions':[sr.action('open','личез')]}):self.route('хочу поиграть в шахматы')
        self.assertEqual(self.core.calls,[('open','личез')])
    def test_ai_unmentioned(self):
        with patch.object(sr,'ask',return_value={'reply':'','actions':[sr.action('open','ютуб')]}):self.route('хочу поиграть в шахматы')
        self.assertFalse(self.core.calls)
    def test_wrong_verb(self):
        with patch.object(sr,'ask',return_value={'reply':'','actions':[sr.action('close','телеграм')]}):self.route('можно открыть телеграм')
        self.assertFalse(self.core.calls)
    def test_question(self):
        with patch.object(sr,'ask',return_value={'reply':'Ответ','actions':[]}) as ask:self.route('как открыть телеграм');self.assertFalse(ask.call_args.kwargs['allow_actions'])
    def test_remember_restart(self):
        self.route('запомни, что мой цвет — зелёный');m=Memory(self.router.memory.path);self.assertIn('зелёный',m.facts()[0]['text']);self.assertIn('зелёный',m.context('цвет'))
    def test_forget(self):self.route('запомни Зелёный цвет');self.route('забудь зелёный цвет');self.assertFalse(self.router.memory.facts())
    def test_history_restart(self):
        with patch.object(sr,'ask',return_value={'reply':'56','actions':[]}):self.route('семь на восемь')
        m=Memory(self.router.memory.path);self.assertEqual(m.turns()[0]['answer'],'56');self.assertIn('56',m.context('число'))
    def test_new_dialog(self):
        m=self.router.memory;m.remember('Зелёный');m.add_turn('Вопрос','Ответ');self.route('новый диалог');self.assertNotIn('Ответ',m.context('Вопрос'));self.assertIn('Зелёный',m.context('цвет'));self.assertEqual(len(m.turns()),1)
    def test_disabled(self):
        m=self.router.memory;m.set_enabled(False);m.add_turn('Q','A');self.assertFalse(m.turns());self.assertEqual(m.context('Q'),'')
    def test_secret(self):
        with self.assertRaises(ValueError):self.router.memory.remember('пароль 1234')
        self.router.memory.add_turn('api key blah','ответ');self.assertFalse(self.router.memory.turns())
    def test_delete(self):
        m=self.router.memory;m.remember('факт');m.delete('fact',m.facts()[0]['id']);m.add_turn('вопрос','ответ');m.clear('history');self.assertFalse(m.facts());self.assertFalse(m.turns())
    def test_no_memory_for_actions(self):
        self.router.memory.remember('предпочтение');self.router.history=[{'role':'user','content':'test'}]
        with patch.object(sr,'ask',return_value={'reply':'','actions':[sr.action('open','личез')]}) as ask:self.route('хочу поиграть в шахматы');self.assertEqual(ask.call_args.kwargs['memory'],'')
    def test_chat(self):
        self.route('поболтаем');self.router.route('пока');self.assertEqual(self.router.chat_until,0)
    def test_install_rollback(self):
        base=pathlib.Path(self.tmp.name)/'SylphiaDesktop';dst=base/'web05';(dst/'ui_libs').mkdir(parents=True);(dst/'web').mkdir();
        for f in ('avatar_bridge.py','speech_patch.py','sylphia.py'):(base/f).write_text('old')
        for f in ('controller.py','smart_router.py','smart_bridge.py','web/index.html','web/app.js'):(dst/f).write_text('old')
        env={**os.environ,'LOCALAPPDATA':self.tmp.name};script=str(pathlib.Path(__file__).parent/'install_07.py')
        for args in ([],[],['--rollback']):subprocess.run([sys.executable,script,*args],env=env,check=True,capture_output=True)
        self.assertEqual((dst/'controller.py').read_text(),'old');self.assertFalse((dst/'memory_store.py').exists())
if __name__=='__main__':unittest.main()
