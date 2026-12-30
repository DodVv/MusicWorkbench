"""Optional electric lead extraction. No recording-specific times or tuning assumptions."""
from math import log1p
import numpy as np
from scipy.fft import rfft
from scipy.ndimage import gaussian_filter1d, median_filter
from scipy.signal import find_peaks


def body_hint(frame, strip, shear, direction, fit):
    """Fallback for a cropped nut. Estimate a region, never a specific finger."""
    import cv2
    if len(fit.wires)<10 or not .035 <= fit.exponent <= .085 or strip.width < 21:
        return None
    depth=int(strip.width)
    roi=strip.rectify(frame,shear,depth)[:,::direction]
    y,cr,cb=cv2.split(cv2.cvtColor(roi,cv2.COLOR_BGR2YCrCb))
    light=np.median(y[int(.73*depth):int(1.27*depth)],axis=0)
    last=fit.wires[-1]
    gap=fit.wires[-1]-fit.wires[-2]
    axis=np.arange(len(light))
    interior=light[(axis>last-7*gap)&(axis<last)]
    if not len(interior):return None
    base=np.median(interior)
    if not 35<base<160:return None
    bright=gaussian_filter1d((light>max(164,base+45)).astype(float),max(1,gap*.38))
    end=np.flatnonzero((axis>last-2*gap)&(axis<last+6*gap)&(bright>.62))
    if not len(end):return None
    border=end[0]
    # Extrapolate from the bridge-side end of a typical 21–24 fret neck.
    # Require the hand to cross both the neck and its lower edge.
    skin=((cr>133)&(cb<132)&(y>base+28)&(y<250)).astype(float)
    crossing=skin[depth:int(1.45*depth)].mean(axis=0)*skin[int(1.42*depth):int(1.93*depth)].mean(axis=0)
    z=fit.exponent*(last-axis)/gap
    fret=22.-np.log1p(np.maximum(-.8,z))/fit.exponent+log1p(max(-.8,(last-border)*fit.exponent/gap))/fit.exponent
    mask=(fret>1)&(fret<19)&(axis<border-2*gap)
    density=gaussian_filter1d(crossing*mask,depth*.28)
    k=int(density.argmax())
    if density[k]<.13 or not mask[k]:return None
    if np.any((abs(axis-k)>depth*2.7)&(density>.72*density[k])):return None
    weights=crossing*mask*(abs(axis-k)<depth*1.5)
    if weights.sum()<.08*depth:return None
    return round(float(np.average(fret,weights=weights)),1)


def supported_hints(hints):
    # Reject isolated fits and bound interpolation over brief occlusions.
    stable=[]
    for i,(t,x) in enumerate(hints):
        near=[y for u,y in hints[max(0,i-4):i+5] if abs(t-u)<2.1 and abs(y-x)<3.6]
        if len(near)>=2:stable.append((t,round(float(np.median(near)),1)))
    return stable


def melody(notes,audio,rate,analysis):
    """Find one line through attack groups, including an option to skip leakage."""
    from .transcribe import _attacks
    groups=_attacks(notes)
    if not groups:return notes
    win=np.hanning(round(.065*rate))
    def power(n):
        m=n['midi']
        f=440*2**((m-69)/12)*4096/rate
        values=[]
        for dt in (.034,.072,.123):
            if dt>n['end']-n['time']+.002:break
            a=max(0,round((n['time']+dt)*rate)-len(win)//2)
            clip=audio[a:a+len(win)]
            if len(clip)<len(win):break
            mag=abs(rfft(clip*win,n=4096))
            def peak(h):
                k=round(f*h)
                return mag[max(1,k-1):k+2].max(initial=0.)
            values.append(min(1.,(peak(1)+.35*peak(2)+.2*peak(3))/(mag[13:440].max()+1e-8)))
        return float(np.median(values)) if values else .5

    # Each state ends in a selected attack. Short gaps can bridge a spurious attack.
    states=[]
    best=0.
    last=None
    for i,g in enumerate(groups):
        layer=[]
        for n in g:
            t=n['time']
            energy=power(n)
            note_score=1.45*energy+1.4*n['confidence']-.86
            if energy<.34:
                note_score-=.44
            if len(g)>1:
                note_score+=min(.28,1.25*(n['end']-t))
                note_score+=.036*max(-12,n['midi']-max(a['midi'] for a in g))
            choices=[(0.,None)]
            for prior in states[-5:]:
                for score,prev,link in prior:
                    gap=t-prev['time']
                    delta=abs(n['midi']-prev['midi'])
                    jump=max(0,delta-4)
                    penalty=min(1.9,.14*jump)*max(0,1-gap/.70)
                    if gap<.08 and delta>4:penalty+=.28
                    choices.append((score-penalty,link))
            if i>=5:choices.append((states[i-5][0][0],states[i-5][0][2]))
            score,link=max(choices,key=lambda a:a[0])
            layer.append((score+note_score,n,(n,link)))
        layer.sort(key=lambda a:-a[0])
        states.append(layer)
        if layer[0][0]>best:
            best,_,last=layer[0]
    chosen=[]
    while last:
        n,last=last
        chosen.append(n)
    if not chosen or len(chosen)<.45*len(groups):return notes
    chosen.reverse()
    analysis['filtered']=len(notes)-len(chosen)

    return chosen

def articulation(notes, path):
    """Vibrato requires periodic pitch deviations. Ambiguous transitions stay hints."""
    from .transcribe import _decode
    from .expressions import contour
    from .techniques import _motion, _attack
    audio=_decode(str(path),allow_silence=True)
    ordered=sorted(notes,key=lambda a:a['time'])
    for i,n in enumerate(ordered):
        if n.get('technique') or not n['fret']:continue
        nxt=ordered[i+1] if i+1<len(ordered) else None
        stop=min(n['end'],nxt['time'] if nxt else n['end'],n['time']+2.5)
        if stop-n['time']>=.34:
            base=n['midi']
            times=np.arange(n['time']+.025,stop-.015,.008)
            pitch,q,db,_=contour(audio,times,base-1.35,base+1.35).T
            ok=(q>.40)&(db>max(-62,np.max(db)-23))&(abs(pitch-base)<.86)
            # Ignore unpitched tails, but never interpolate across a gap.
            for ix in np.split(np.flatnonzero(ok),np.where(np.diff(np.flatnonzero(ok))>1)[0]+1):
                if len(ix)<37:continue
                y=gaussian_filter1d(median_filter(pitch[ix]-base,3),1.)
                if abs(np.median(y))>.4 or np.ptp(y)>1.2:continue
                peaks=find_peaks(y,distance=11,prominence=.14)[0]
                troughs=find_peaks(-y,distance=11,prominence=.14)[0]
                if len(peaks)<2 or len(troughs)<2:continue
                gaps=np.r_[np.diff(peaks),np.diff(troughs)]
                if gaps.min()<12 or gaps.max()>31 or gaps.std()>4:continue
                lag=int(round(np.median(gaps)))
                if np.corrcoef(y[lag:],y[:-lag])[0,1]>.60:
                    n.update(technique='vibrato',soloRate=round(125/lag,1))
                    break
        if n.get('technique') or not nxt:continue
        interval=nxt['midi']-n['midi']
        if not (1<=abs(interval)<=5 and .075<=nxt['time']-n['time']<=.58 and
                -.04<=nxt['time']-n['end']<=.07):continue
        motion=_motion(audio,n,nxt)
        if motion not in ('slide','hammer','pull'):continue
        body,pre,floor,rise,noise,burst=_attack(audio,nxt['time'])
        if min(body,pre)-floor>5 or rise>5 or burst>10:continue
        if motion!='slide' and noise>-29:continue
        # Hand action is ambiguous even when the pitch transition is clear.
        n['soloReview']=motion

def sustain(notes,path,bpm):
    """Keep a continuous lead across quiet tails; do not extend past another attack."""
    from .transcribe import _decode,RATE
    audio=_decode(str(path),allow_silence=True)
    window=np.hanning(round(.076*RATE))
    def strength(t,midi):
        start=round(t*RATE)-len(window)//2
        if start<0 or start+len(window)>len(audio):return 0.
        mag=abs(rfft(audio[start:start+len(window)]*window,n=8192))
        k=round(440*2**((midi-69)/12)*8192/RATE)
        return float(mag[k-2:k+3].max()/max(.5,mag[20:600].max()))
    for a,b in zip(notes,notes[1:]):
        if a.get('technique') or b.get('technique') or a['tick']>=b['tick']:continue
        gap=b['time']-a['end']
        if gap>.035:
            end=a['end']
            for dt in np.arange(.018,min(.38,gap),.018):
                if strength(a['end']+dt,a['midi'])<.65:break
                end=a['end']+dt
            if end-a['end']>=.045:
                a['end']=round(min(b['time'],float(end)),5)
                unit=60 if a.get('soloGrid') else 120
                held=round((a['end']-a['time'])*bpm*8/unit)*unit
                a['ticks']=min(b['tick']-a['tick'],max(a['ticks'],held))
        if a['end']>b['time'] and a['string']!=b['string'] and a['midi']!=b['midi']:
            tail=min(a['end'],b['time']+.28)
            if tail-b['time']>.06 and np.median([strength(t,a['midi']) for t in
                    np.linspace(b['time']+.025,tail-.015,5)])>.65:
                continue
        if a['end']>b['time']:
            a['end']=b['time']
            a['ticks']=min(a['ticks'],b['tick']-a['tick'])
            a.pop('letRing',None)
