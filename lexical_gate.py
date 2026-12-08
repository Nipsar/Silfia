"""Conservative local audio checks; no model downloads or network calls."""
import math
import numpy as np
from scipy.signal import resample_poly


def speech_evidence(frames, rate):
    """Reject stationary vocalizations/breath, not merely quiet audio.
    Returns (accepted, reason). Heuristic, not a word recognizer.
    """
    x=np.frombuffer(b''.join(frames),dtype='<i2').astype(np.float32)
    if rate!=16000:
        g=math.gcd(rate,16000);x=resample_poly(x,16000//g,rate//g)
    if len(x)<3200:return False,'short'
    # 40 ms windows, 20 ms hop; analyse spectral envelope, not loudness alone.
    windows=np.lib.stride_tricks.sliding_window_view(x,640)[::320].copy()
    windows-=windows.mean(axis=1,keepdims=True)
    rms=np.sqrt(np.mean(windows**2,axis=1)); peak=float(np.percentile(rms,95))
    active=rms>=max(75.,peak*.10)
    if active.sum()<7:return False,'short'
    windows=windows[active]; rms=rms[active]
    # Estimate periodicity of voiced phonemes; breath/random noise has no stable pitch.
    spec=np.fft.rfft(windows,n=2048,axis=1)
    ac=np.fft.irfft(abs(spec)**2,n=2048,axis=1)
    # Correct for decreasing overlap at longer lags.
    lags=np.arange(35,251)
    periodic=np.max(ac[:,lags]/np.maximum(ac[:,0,None],1e-8)*640/(640-lags),axis=1)
    if np.count_nonzero(periodic>.43)<2:return False,'unvoiced'
    # Relative spectral shape (independent of volume). Stationary humming and
    # sustained vowels have little phonetic variation. Ignore very quiet edges.
    strong=rms>=max(100.,peak*.30)
    power=abs(np.fft.rfft(windows[strong]*np.hanning(640),n=1024,axis=1))**2
    if len(power)<4:return False,'short'
    freqs=np.fft.rfftfreq(1024,1/16000)
    edges=[80,250,500,800,1200,1800,2600,3800,5500,7600]
    bands=np.stack([power[:,(freqs>=a)&(freqs<b)].sum(axis=1) for a,b in zip(edges,edges[1:])],axis=1)
    shape=np.sqrt(bands/np.maximum(bands.sum(axis=1,keepdims=True),1e-8))
    # Smooth over three windows to suppress random frame-level fluctuations.
    shape=(shape[:-2]+shape[1:-1]+shape[2:])/3
    center=np.median(shape,axis=0)
    variation=float(np.percentile(np.linalg.norm(shape-center,axis=1),85))
    if variation<(.09 if active.sum()<22 else .15):return False,'stationary'
    return True,'speech-like'
