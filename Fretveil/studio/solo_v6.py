"""Basic Pitch plus a separate neural contour, normalized YIN and harmonic support."""
from pathlib import Path
import logging
import subprocess
import numpy as np
from scipy.signal import resample_poly
from .transcribe import RATE,_decode
from .solo_v4 import free

HOP=.0125


def neural(x):
    worker=Path(__file__).resolve().with_name('crepe_cpu.py')
    python=worker.parents[2]/'runtime'/'py313'/'python.exe'
    if not python.exists():return None
    data=resample_poly(x,320,441).astype('<f4')
    try:
        out=subprocess.run([str(python),'-I','-B',str(worker)],input=data.tobytes(),capture_output=True,
                           check=True,timeout=45+len(data)//16000,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        result=np.frombuffer(out.stdout,dtype='<f4').reshape(-1,2)
        if len(result)==len(data)//200+1 and np.isfinite(result).all():return result
    except (ValueError,OSError,subprocess.SubprocessError):
        logging.exception('CREPE unavailable, retaining YIN and spectrum checks')
    return None


def measure(x,raw):
    """Fixed-length difference function with a cumulative mean normalizer."""
    from scipy.fft import rfft,irfft
    times=np.arange(0,len(x)/RATE,HOP)
    out=[]
    for start in range(0,len(times),192):
        idx=np.rint(times[start:start+192,None]*RATE).astype(int)+np.arange(-640,640)
        idx=idx.clip(0,len(x)-1)
        block=x[idx].astype('d')
        front=block[:,:960]
        corr=irfft(rfft(block,2048)*rfft(front,2048).conj(),2048)[:,1:321]
        energy=np.cumsum(block**2,axis=1)
        diff=np.maximum(0,energy[:,959,None]+energy[:,960:1280]-energy[:,:320]-2*corr)
        norm=diff*np.arange(1,321)/(np.cumsum(diff,axis=1)+1e-12)
        valleys=(norm[:,1:-1]<norm[:,:-2])&(norm[:,1:-1]<=norm[:,2:])&(norm[:,1:-1]<.26)
        valleys[:,:14]=False
        k=np.where(valleys.any(1),valleys.argmax(axis=1)+1,99)
        ii=np.arange(len(k))
        a,b,c=(norm[ii,k+j] for j in (-1,0,1))
        lag=k+1+(.5*(a-c)/np.maximum(1e-9,a+c-2*b)).clip(-.5,.5)
        pitch=69+12*np.log2(RATE/lag/440)
        window=np.hanning(1280)
        spec=abs(rfft(block*window,8192))
        mix=abs(rfft(raw[idx.clip(0,len(raw)-1)]*window,8192))
        top=30+spec[:,30:580].argmax(axis=1)
        main=69+12*np.log2(top*RATE/8192/440)
        def strength(v,f):
            bins=np.rint(440*2**((f-69)/12)*8192/RATE).astype(int)
            return v[ii[:,None],bins[:,None]+np.arange(-2,3)].max(1)/v[:,25:580].max(1).clip(.02)
        out.append(np.column_stack((pitch,(1-b)*valleys.any(1),main,strength(spec,pitch),
                                    strength(mix,pitch),strength(mix,main))))
    return np.vstack(out)

def fill(song,z,v,features,offset=0.):
    """Fill open time only. No stealing an existing note or splitting a bend."""
    from .transcribe import DT
    from itertools import groupby
    from bisect import bisect_left
    notes=song['notes']
    times=[n['time'] for n in notes]
    frames,onsets,low=features
    scale=song['bpm']*8
    added=[]
    def key(j):
        pitch,confidence=z[j]
        if confidence<.36 or abs(pitch-round(float(pitch)))>.49:return None
        return round(float(pitch))
    for m,group in groupby(range(min(len(z),len(v))),key):
        g=list(group)
        if not m or len(g)<6 or not low<=m<low+frames.shape[1]:continue
        start=offset+g[0]*HOP
        end=offset+(g[-1]+1)*HOP
        i=bisect_left(times,start)
        if i<1 or i>=len(notes):continue
        a,b=notes[i-1:i+1]
        if (a['end']>start+.055 or b['time']<end-.012 or b['time']-a['end']<.073
            or b['time']-a['end']>.55 or a.get('technique') or a.get('soloReview')
            or a.get('letRing') or a.get('manual') or b.get('manual') or a['midi']==m
            or min(abs(m-a['midi']),abs(m-b['midi']))>5):continue
        if np.median(z[g,1])<.58 or np.mean(abs(v[g,2]-m)<.5)<.7 or np.median(v[g,5])<.5:continue
        if np.mean((abs(v[g,0]-m)<.55)&(v[g,1]>.73))<.45:continue
        k=round((start-offset)/DT)
        level=float(frames[max(0,k-1):k+6,m-low].max(initial=0))
        attack=float(onsets[max(0,k-4):k+3,m-low].max(initial=0))
        if level<.4 or attack<.34:continue
        start=max(start,a['end'])
        end=min(end,b['time'])
        tick=max(a['tick']+a['ticks'],round((start-song['offset'])*scale/30)*30)
        stop=min(b['tick'],round((end-song['offset'])*scale/30)*30)
        if stop-tick<30 or end-start<.065:continue
        if b['midi']==m and b['time']-end<.035:continue
        if any(q['end']>start and q['time']<end or q['tick']<stop and tick<q['tick']+q['ticks']
               for q in notes[max(0,i-16):i+1]+added[-2:]):continue
        choices=[]
        for j,base in enumerate(song['tuning'],1):
            f=m-base-song['capo']
            if not 0<=f<=24-song['capo']:continue
            cost=sum(abs(q['fret']-f)+.6*abs(q['string']-j) for q in (a,b))
            if max(abs(q['fret']-f) for q in (a,b))<=5:choices.append((cost,j,f))
        if not choices:continue
        _,j,f=min(choices)
        added.append(dict(time=round(start,5),end=round(end,5),tick=int(tick),ticks=int(stop-tick),
                          midi=m,string=j,fret=f,soloGrid=30,soloEnsemble=True,
                          confidence=round(float(min(level,np.median(z[g,1]))),4)))
    notes.extend(added)
    notes.sort(key=lambda n:n['time'])
    return len(added)


def assess(song,z,v,features,offset=0.):
    notes=song['notes']
    stats=song['soloAnalysis']
    stats.update(version=6,crepe=z is not None,extraAttacks=0)
    if z is not None and features and song.get('hand') is None:
        stats['extraAttacks']=fill(song,z,v,features,offset)
    for i,n in enumerate(notes):
        t=n['time']
        end=min(n['end'],notes[i+1]['time'] if i+1<len(notes) else n['end'],t+.23)
        a=max(0,round((t+.019-offset)/HOP))
        b=min(len(v),round((end-.01-offset)/HOP))
        if b-a<3:continue
        y,q,peak,ratio,mix,direct=v[a:b].T
        def vote(f,valid):
            if valid.mean()<.44:return None
            m=round(float(np.median(f[valid])))
            return m if np.mean(valid&(abs(f-m)<.5))>=.44 else None
        yin=vote(y,q>.74)
        spectral=vote(peak,direct>.28)
        c=None
        if z is not None and b<=len(z):
            f,h=z[a:b].T
            c=vote(f,h>.38)
        n['soloVotes']=dict(crepe=c,yin=yin,peak=spectral)
        if c and c!=n['midi'] and c in (yin,spectral):
            n['soloConflict']=c
            if n['midi']-c in (12,19,24) and c==yin:n['soloHarmonic']=True
    stats['consensus']=sum(sum(m==n['midi'] for m in n.get('soloVotes',{}).values())>=2 for n in notes)
    stats['conflicts']=sum('soloConflict' in n for n in notes)


def refine(song,audio,target,features,offset=0.,clips=None):
    x,raw=clips if clips is not None else (_decode(str(audio)),_decode(str(target)))
    z=neural(x)
    v=measure(x,raw)
    assess(song,z,v,features,offset)
