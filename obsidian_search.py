"""Dedicated, local Obsidian native-search script; no LLM or HTTP calls."""
import os
import re
import json
from pathlib import Path
from urllib.parse import urlencode, quote
import obsidian_tools as vault_tools
import interrupt_runtime as rt

SEARCH_TEMPLATE = 'obsidian://search?{parameters}'
# Commands use case-insensitive matches, but the query retains original spelling.
SCOPE = r'(?:по\s+(?:(?:моим|личным)\s+)?заметкам|в\s+(?:(?:моих|личных)\s+)?заметках|в\s+заметк(?:и|у)|(?:в|по)\s+(?:обсидиан(?:е|у|и)?|обсидиане|obsidian)|в\s+втором\s+мозге)'
VERB = r'(?:найди|найти|поищи|ищи|искать|поиск(?:ать)?|отыщи|(?:сделай|запусти|открой|выполни|проведи)\s+поиск)'
SEP = r'[\s,;:–—]+'


def spoken_query(text):
    text = str(text).strip()
    # Remove automatic sentence-ending punctuation, not C++, #tags, paths, etc.
    text = re.sub(r'[.!?]+$', '', text).strip()
    return text


def topic(text):
    text = spoken_query(text).strip(' ,;:–—')
    text = re.sub(r'^(?:(?:мне|пожалуйста|информацию|информацию\s+о|на\s+тему|по\s+теме|по\s+запросу|про|об|о)\s+)+', '', text, flags=re.I)
    return re.sub(r'[,\s]+пожалуйста$', '', text, flags=re.I).strip()


def intent(text):
    """Return ('search', query) or None. Empty query starts two-step mode."""
    s = str(text).strip()
    s = re.sub(r'^(?:(?:пожалуйста|давай|можешь|можно)'+SEP+r')+', '', s, flags=re.I)
    s = spoken_query(s)
    # Scope before query, scope after query, or standalone scope.
    m = re.fullmatch(VERB+SEP+SCOPE+r'(?:'+SEP+r'(.*))?', s, re.I|re.S)
    if m: return 'search', topic(m[1] or '')
    m = re.fullmatch(VERB+SEP+r'(.+?)'+SEP+SCOPE+r'(?:[,\s]+пожалуйста)?', s, re.I|re.S)
    if m: return 'search', topic(m[1])
    m = re.fullmatch(SCOPE+r'(?:'+SEP+r'(.*))?', s, re.I|re.S)
    if m:
        tail = re.sub(r'^'+VERB+r'(?:'+SEP+r'|$)', '', m[1] or '', flags=re.I)
        return 'search', topic(tail)
    m = re.fullmatch(r'(?:найди|поищи|ищи|поиск)'+SEP+r'(?:мне\s+)?заметк(?:у|и|ок)(?:'+SEP+r'(.*))?',s,re.I|re.S)
    if m:return 'search', topic(m[1] or '')
    return None


def vault_id(root, registry=None):
    """Prefer exact configured path in Obsidian's local vault registry."""
    if registry is None:
        appdata = os.environ.get('APPDATA')
        registry = Path(appdata)/'obsidian'/'obsidian.json' if appdata else None
    if registry is None or not Path(registry).is_file():
        # Standard URI also supports the vault's folder name.
        return root.name
    try:
        records = json.loads(Path(registry).read_text(encoding='utf-8-sig'))['vaults']
        if not isinstance(records, dict):raise ValueError()
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError('Не удалось прочитать список хранилищ Obsidian. Открой Obsidian и проверь хранилище.') from None
    ids=[]
    for key, item in records.items():
        if not isinstance(item,dict) or not isinstance(item.get('path'),str):continue
        try:
            if os.path.normcase(str(Path(item['path']).resolve())) == os.path.normcase(str(root.resolve())):
                ids.append(str(key))
        except (OSError,RuntimeError):continue
    if len(ids)==1:return ids[0]
    if len(ids)>1:raise ValueError('В Obsidian зарегистрировано несколько записей для этой папки. Проверь список хранилищ.')
    raise ValueError('Эта папка не зарегистрирована в Obsidian. Открой её как хранилище один раз.')


def build_uri(root, query, registry=None):
    root = vault_tools.root_for(root)
    q = str(query).strip()
    if not q or not re.search(r'\S',q):raise ValueError('Назови слово или фразу для поиска.')
    if len(q)>500 or any(ord(c)<32 for c in q):raise ValueError('Поисковый запрос должен быть одной строкой до 500 символов.')
    return SEARCH_TEMPLATE.format(parameters=urlencode({'vault':vault_id(root,registry),'query':q},quote_via=quote))


def open_search(root, query, launcher=None, registry=None):
    """Launch the official URI via Windows shell, no keystrokes or clipboard."""
    rt.check()
    uri = build_uri(root, query, registry)
    rt.check()
    if launcher is None: launcher=getattr(os,'startfile',None)
    if launcher is None:raise RuntimeError('Встроенный поиск из Сильфии предназначен для Windows.')
    try:launcher(uri)
    except OSError:raise RuntimeError('Не удалось открыть поиск Obsidian. Запусти Obsidian вручную и проверь встроенный плагин Поиск.') from None
    rt.check()
    print('[Obsidian Search] Запрос передан встроенному поиску.',flush=True)
    return 'Передала запрос в поиск Obsidian.'


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='Открыть встроенный поиск Obsidian')
    parser.add_argument('query');parser.add_argument('--vault',default=str(vault_tools.DEFAULT))
    args=parser.parse_args();print(open_search(args.vault,args.query))
