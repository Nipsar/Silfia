# -*- coding: utf-8 -*-
"""Irene TTS plugin, with independent cache identity for every voice."""
from pathlib import Path
import sys, os
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sylphia_silero import SPEAKERS, load_model, synthesize
PROJECT = Path(__file__).resolve().parent.parent

def init(core):
    load_model(PROJECT)

def writer(speaker):
    def to_wav(core, text, filename):
        synthesize(PROJECT, text, speaker, filename)
    return to_wav

def start(core):
    return {'name':'Сильфия — Silero V5', 'version':'1.2', 'require_online':False,
            'tts': {'sylphia_silero_'+s+suffix:(init,None,writer(s)) for s in SPEAKERS for suffix in ('','_v08','_v081_'+os.environ.get('SYLPHIA_EN_VOICE','en_0'))}}
