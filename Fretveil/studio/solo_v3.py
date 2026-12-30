import numpy as np
from itertools import groupby
from .transcribe import RATE,DT

def candidates(notes,x,frames,onsets,low):
    win=np.hanning(1200)
    for a,b in zip(notes,notes[1:]):
        t,u=a['time'],b['time']
        if not .14<u-t<.44 or abs(a['midi']-b['midi'])>8:continue
        def trace():
            for i in range(round((t+.056)/DT),round((u-.019)/DT)):
                j=round(i*DT*RATE)
                if j<600 or j+600>len(x):continue
                v=abs(np.fft.rfft(x[j-600:j+600]*win,8192))
                k=36+np.argmax(v[36:520])
                m=69+12*np.log2(k*RATE/8192/440)
                yield (round(m) if abs(m-round(m))<.39 and v[k]>.04 else None,i)
        for m,g in groupby(trace(),lambda z:z[0]):
            ii=[i for _,i in g]
            if m is None or len(ii)<4 or m in (a['midi'],b['midi']):continue
            if max(abs(m-a['midi']),abs(m-b['midi']))>6 or not low<=m<low+frames.shape[1]:continue
            i,h=ii[0],ii[-1]
            if u-i*DT<.065:continue
            level=float(frames[i-1:h+1,m-low].max())
            attack=float(onsets[i-4:i+3,m-low].max())
            yield a,b,m,i,h,level,attack

def recover(notes,x,frames,onsets,low,reference):
    from .transcribe import _decode
    raw=_decode(str(reference),allow_silence=True) if reference else x
    best={}
    held={}
    for n in notes:
        held.setdefault(n['midi'],[]).append((n['time'],n['end']))
    window=np.hanning(1440)
    for a,b,m,i,h,level,attack in candidates(notes,x,frames,onsets,low):
        if level<.49 or attack<.25 or h-i<4:continue
        # An overlapping model tail can hide a fresh attack. Require renewed
        # frame activity as well as onset evidence in this case.
        if attack<.55 and any(t<i*DT<end for t,end in held.get(m,())):
            if attack<.42 or level-float(frames[max(0,i-7):i,m-low].min())<.055:continue
        # Reject continuous passing tones inside a short slide.
        if h-i<6 and min(abs(m-a['midi']),abs(m-b['midi']))==1 and attack<.36:continue
        support=[]
        for j in (i,(i+h)//2,h):
            k=round(j*DT*RATE)
            if k<720 or k+720>len(raw):continue
            v=abs(np.fft.rfft(raw[k-720:k+720]*window,8192))
            idx=round(440*2**((m-69)/12)*8192/RATE)
            peak=idx-4+np.argmax(v[idx-4:idx+5])
            if abs(peak-idx)<=max(2,idx*.022) and v[peak]>.32*max(.04,v[30:520].max()):
                support.append(j)
        if len(support)<2:continue
        score=attack+level+.04*(h-i)+.1*len(support)
        if a['time'] in best and best[a['time']][0]>=score:continue
        best[a['time']]=(score,dict(time=round(i*DT,5),end=round(min(b['time'],(h+2)*DT),5),
            midi=m,confidence=round((level+attack)/2,4),soloRecovered=True))
    notes.extend(v[1] for v in best.values())
    notes.sort(key=lambda n:n['time'])

def pulse(x,bpm):
    # Compare alternating accents with surrounding beats on the full mix.
    if bpm<160 or bpm%2 or len(x)<RATE*12:return []
    view=np.lib.stride_tricks.sliding_window_view(x[:RATE*45],1024)[::110]
    from scipy.signal import correlate
    v=abs(np.fft.rfft(view*np.hanning(1024)))[:,90:405]
    z=np.maximum(0,np.diff(np.log1p(v*20),axis=0)).mean(axis=1)
    z-=z.mean()
    c=correlate(z,z)[len(z)-1:]
    if c[0]<1e-9:return []
    c/=c[0]
    return [round(float(max(c[j-3:j+4])),3) for j in
            [round(i*RATE*60/bpm/110) for i in range(1,9)]]

def fold(song,accents):
    if not accents or min(accents[1::2])<.22 or np.mean(accents[1::2])-np.mean(accents[::2])<.10:return
    if any(n[k]%60 for n in song['notes'] for k in ('tick','ticks')):return
    song['bpm']=song['bpm']//2
    for n in song['notes']:
        n['tick']//=2
        n['ticks']//=2
        n['soloGrid']=30 if n['tick']%60 or n['ticks']%60 else 60

def gestures(notes,x):
    from .expressions import contour
    for i,n in enumerate(notes):
        kind=n.get('technique')
        if kind and kind not in ('bend','slide'):continue
        if n['end']-n['time']<.04:continue
        if kind not in ('bend','slide') and n.get('soloReview')!='slide':continue
        b=notes[i+1] if i+1<len(notes) else None
        base=n['midi']
        if kind=='bend':
            t=np.arange(n['time'],min(n['end'],n['time']+1.5),.008)
            f,q,*_=contour(x,t,base-2,base+6).T
            y=f[q>.45]-base
            height=max(v for _,v in n['bend'])
            if len(y)>=9 and abs(np.median(y[:4]))<.45 and np.sum(abs(y-height)<.38)>=5:
                n['soloMotion']='return' if abs(np.median(y[-4:]))<.35 else 'hold'
                if n['soloMotion']=='hold' and height<=1:
                    n['soloGestureReview']='升高后停留，推弦与短滑音需复听'
                continue
            n.pop('bend',None)
        elif b and n['string']==b['string'] and abs(b['midi']-base)>=2:
            t=np.arange(max(n['time'],b['time']-.15),min(b['end'],b['time']+.09),.008)
            f,q,*_=contour(x,t,min(base,b['midi'])-2,max(base,b['midi'])+2).T
            y=(f[q>.45]-base)*np.sign(b['midi']-base)
            span=abs(b['midi']-base)
            mid=y[(y>.52)&(y<span-.52)]
            if (len(y)>=10 and abs(np.median(y[:4]))<.42 and abs(np.median(y[-4:])-span)<.42
                and len(mid)>=3 and np.sum(np.diff(y)<-.55)<=1 and
                any(np.sum(abs(mid-k)<.24)>=3 for k in range(1,span))):
                n.update(technique='slide',soloMotion='steps')
                n.pop('soloReview',None)
                continue
        n.pop('technique',None)
        n.pop('soloReview',None)
        n['soloGestureReview']='推弦或滑音证据不足，保留原音符待复听'

def finish(song,audio,target,automatic):
    from .transcribe import _decode
    notes=song['notes']
    gestures(notes,_decode(str(audio),allow_silence=True))
    bpm=song['bpm']
    accents=pulse(_decode(str(target),allow_silence=True),bpm) if automatic and bpm>=160 else []
    fold(song,accents)
    song['soloAnalysis'].update(version=3,initialBpm=bpm,accents=accents,
        recovered=sum(bool(n.get('soloRecovered')) for n in notes),
        motionReviews=sum(bool(n.get('soloGestureReview')) for n in notes))
