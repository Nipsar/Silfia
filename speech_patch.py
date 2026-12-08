"""Apply a narrow, idempotent patch to Irene's existing conversation plugin."""
from pathlib import Path
import inspect
import os
import re
import shutil

VOICE_PROMPT = (' Твой ответ будет озвучен. Отвечай естественной русской речью, '
                'без Markdown, звёздочек, заголовков, эмодзи, таблиц и ссылок. '
                'Математические выражения по возможности формулируй словами. '
                'Если нужен код, сначала коротко объясни его словами.')

def sylphia_spoken_text(text):
    """Remove presentation syntax, not the original answer in the chat log."""
    import re
    import unicodedata
    text = str(text or '')
    text = re.sub(r'```[^\n]*\n.*?```', ' Пример кода есть в журнале. ', text, flags=re.S)
    text = re.sub(r'```.*?```', ' Пример кода есть в журнале. ', text, flags=re.S)
    text = re.sub(r'!\[([^\]]*)\]\([^\n)]*\)', r'\1', text)
    text = re.sub(r'\[([^\]]+)\]\([^\n)]*\)', r'\1', text)
    text = re.sub(r'https?://[^\s<>]+', ' ссылка в журнале ', text)
    text = re.sub(r'\[\d+(?:\s*[,–-]\s*\d+)*\]', '', text)
    text = re.sub(r'(?m)^\s*[-=_*]{3,}\s*$', '', text)
    text = re.sub(r'(?m)^\s{0,3}#{1,6}\s*', '', text)
    text = re.sub(r'(?m)^\s*(?:>\s*)+', '', text)
    text = re.sub(r'(?m)^\s*[-+*•]\s+', '', text)
    text = re.sub(r'(?m)^[ \t]*\|?[ \t]*:?-{3,}:?(?:[ \t]*\|[ \t]*:?-{3,}:?)+[ \t]*\|?[ \t]*$', '', text)
    text = re.sub(r'(?m)^[ \t]*\||\|[ \t]*$', '', text)
    text = re.sub(r'(?<=\d)\s*\*\s*(?=\d)', ' умножить на ', text)
    text = text.replace('|', ', ').replace('`', '').replace('**', '').replace('__', '').replace('~~', '')
    text = re.sub(r'(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)', '', text)
    # Keep dates distinct from subtraction.
    text = re.sub(r'(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)', r'\1.\2.\3', text)
    # Turn arithmetic and common numeric symbols into pronounceable Russian.
    for symbol, spoken in [('+','плюс'), ('-','минус'), ('−','минус'), ('×','умножить на'), ('*','умножить на'), ('/','разделить на'), ('÷','разделить на'), ('=','равно'), ('<','меньше'), ('>','больше'), ('≤','меньше или равно'), ('≥','больше или равно'), ('≠','не равно'), ('^','в степени')]:
        text = re.sub(r'(?<=\d)\s*'+re.escape(symbol)+r'\s*(?=\d)', ' '+spoken+' ', text)
    text = re.sub(r'(?<=\d)\s*%', ' процентов', text)
    text = re.sub(r'(?<=\d)\s*°\s*[CcСс]', ' градусов Цельсия', text)
    text = re.sub(r'(?<=\d)\s*°', ' градусов', text)
    text = re.sub(r'(?<=\d)\s*₽', ' рублей', text)
    text = re.sub(r'(?<=\d)\s*km\b', ' километров', text, flags=re.I)
    # Avoid reading decorative glyphs or emoji. Keep ordinary punctuation for prosody.
    text = ''.join(' ' if (unicodedata.category(c) in ('So','Sk','Cf') or c in '\ufe0f\ufe0e\u20e3') else c for c in text)
    text = re.sub(r'[#*_~`{}\[\]<>\\]+', ' ', text)
    text = re.sub(r'[ \t]*\n(?:[ \t]*\n)*[ \t]*', '. ', text)
    text = re.sub(r'([.!?])\s*\.', r'\1 ', text)
    text = re.sub(r'\s+([,.;:!?])', r'\1', text)
    text = re.sub(r'\s+', ' ', text).strip(' ,.;:')
    return text or 'Ответ есть в журнале.'


def ensure_voice_patch(project):
    path = Path(project) / 'plugins' / 'plugin_boltalka_vsegpt.py'
    if not path.is_file():
        return 'Плагин общения не найден; очистка озвучки не применена.'
    original = path.read_text(encoding='utf-8-sig')
    if '# SYLPHIA_VOICE_CLEANUP_022' in original:
        return ''
    code = original
    # Match both the original plugin and our Gemini retry version.
    code, n1 = re.subn(r'core\.(say|play_voice_assistant_speech)\(response\["content"\]\)', r'core.\1(sylphia_spoken_text(response["content"]))', code)
    code, n2 = re.subn(r'core\.(say|play_voice_assistant_speech)\(answer\)', r'core.\1(sylphia_spoken_text(answer))', code)
    if n1 != 1 or n2 != 1:
        raise ValueError('Версия плагина общения отличается. Файл не изменён.')
    marker = "        if system != '':"
    if code.count(marker) != 1:
        raise ValueError('Не найдена настройка системного промпта. Файл не изменён.')
    code = code.replace(marker, '        system = (str(system or "") + '+repr(VOICE_PROMPT)+').strip()\n'+marker, 1)
    insertion = code.find('class ChatApp:')
    if insertion < 0: raise ValueError('Класс ChatApp не найден. Файл не изменён.')
    code = code[:insertion] + '# SYLPHIA_VOICE_CLEANUP_022\n' + inspect.getsource(sylphia_spoken_text) + '\n\n' + code[insertion:]
    # Don't touch unrelated code or JSON (API key, model, custom settings).
    compile(code, str(path), 'exec')
    backup = path.with_name(path.name+'.before-sylphia-022.bak')
    if not backup.exists(): shutil.copy2(path, backup)
    tmp = path.with_name(path.name+'.sylphia.tmp')
    tmp.write_text(code, encoding='utf-8')
    os.replace(tmp,path)
    return 'Озвучивание Gemini обновлено. Исходный плагин сохранён в резервной копии.'
