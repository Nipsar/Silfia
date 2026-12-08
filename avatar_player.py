"""Tk PNG animation player. All frames bundled, no additional dependencies."""
import base64, json, time, zipfile
import tkinter as tk
from pathlib import Path

LABELS={'Idle':'Ожидание','Listening':'Слушает','Thinking':'Думает','Speaking':'Говорит','Happy':'Радуется','Confused':'Уточняет','Sleep':'Спит','WakeUp':'Просыпается','Error':'Ошибка'}

class AvatarPlayer:
    def __init__(self, canvas, path):
        self.canvas=canvas; self.archive=zipfile.ZipFile(path); self.meta=json.loads(self.archive.read('manifest.json'))
        self.state='Sleep'; self.started=time.monotonic(); self.signature=None; self.image=None; self.item=None
    def set(self,state):
        if state!=self.state:
            self.state=state; self.started=time.monotonic(); self.signature=None
    def tick(self):
        c=self.canvas; w,h=c.winfo_width(),c.winfo_height()
        if w<10 or h<10: return
        meta=self.meta[self.state]; durations=meta['durations']; total=sum(durations)
        elapsed=int((time.monotonic()-self.started)*1000)
        elapsed=min(elapsed,total-1) if self.state=='WakeUp' else elapsed%total
        idx=0
        while elapsed>=durations[idx]: elapsed-=durations[idx]; idx+=1
        sourcew,sourceh=meta['source_size']
        fits=[v for v in meta['widths'] if v<=w-10 and round(v*sourceh/sourcew)<=h-10]
        width=max(fits) if fits else min(meta['widths'])
        factor=max(1,(width+max(1,w-10)-1)//max(1,w-10),(round(width*sourceh/sourcew)+max(1,h-10)-1)//max(1,h-10))
        sig=(self.state,idx,width,factor,w,h)
        if sig==self.signature: return
        pic=tk.PhotoImage(data=base64.b64encode(self.archive.read(f'{self.state}/{width}/{idx:03}.png')).decode('ascii'),format='png')
        if factor>1: pic=pic.subsample(factor,factor)
        if self.item is None or not c.find_withtag(self.item):
            c.delete('all'); self.item=c.create_image(w/2,h/2,image=pic,anchor='center')
        else:
            c.coords(self.item,w/2,h/2); c.itemconfigure(self.item,image=pic)
        self.image=pic; self.signature=sig
