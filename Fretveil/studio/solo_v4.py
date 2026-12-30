"""Local solo refinements after timing, technique and string assignment."""
import numpy as np
from scipy.ndimage import gaussian_filter1d, median_filter
from .expressions import contour
from .techniques import _attack, valid_link, _motion
from .transcribe import _decode, RATE


def free(notes, n, string):
    # Check both the audible tail and written duration, including tied notes.
    return all(b is n or b['string'] != string or
               ((b['end'] <= n['time'] and b['tick']+b['ticks'] <= n['tick']) or
                (b['time'] >= n['end'] and b['tick'] >= n['tick']+n['ticks']))
               for b in notes)


def correct_jump(n, l, r, song, x, raw):
    """Require a sustained peak near the hand and independent mix support."""
    t, end = n['time'], n['end']
    if (n.get('confidence',1) >= .5 or not .12 <= end-t <= .26 or
        abs(n['fret']+song['capo']-n.get('handCenter',n['fret']+song['capo'])) < 5 or
        min(abs(n['fret']-b['fret']) for b in (l,r)) < 5 or
        r['time']-l['time'] > .45 or n.get('soloReview') or l.get('soloReview')):
        return
    window = np.hanning(1200)
    block = []
    for time in np.arange(t+.025,end-.012,.01):
        j = round(time*RATE)
        if j<600 or j+600>min(len(x),len(raw)):return
        v,w = [abs(np.fft.rfft(y[j-600:j+600]*window,8192)) for y in (x,raw)]
        peak = 36+np.argmax(v[36:520])
        p = 69+12*np.log2(peak*RATE/8192/440)
        m = round(p)
        old = round(440*2**((n['midi']-69)/12)*8192/RATE)
        block.append((m if abs(m-p)<.35 and v[peak]>max(.05,1.8*v[old-2:old+3].max()) else None,
                      w[peak-2:peak+3].max()>.4*max(.05,w[30:520].max())))
    if len(block)<9:return
    m=block[-1][0]
    if m is None or m==n['midi'] or m in (l['midi'],r['midi']):return
    if sum(p==m for p,_ in block)<max(8,.56*len(block)) or sum(p==m and q for p,q in block)<4:return
    options=[]
    for string,base in enumerate(song['tuning'],1):
        fret=m-base-song['capo']
        if (1<=fret<=24-song['capo'] and abs(fret+song['capo']-n['handCenter'])<=3
            and max(abs(fret-b['fret']) for b in (l,r))<=3 and free(song['notes'],n,string)):
            options.append((abs(fret+song['capo']-n['handCenter']),string,fret))
    if options:
        _,string,fret=min(options)
        n.update(soloJump=[n['midi'],n['string'],n['fret']],midi=m,string=string,fret=fret)


def positions(song,x,raw):
    notes=song['notes']
    for l,n,r in zip(notes,notes[1:],notes[2:]):
        if any(b.get('manualPosition') or b.get('manual') or b.get('technique') or b.get('letRing')
               for b in (l,n,r)):continue
        if not l['tick']<n['tick']<r['tick']:continue
        correct_jump(n,l,r,song,x,raw)
        if (n.get('soloJump') or l['string']!=r['string'] or l['string']==n['string']
            or l['midi']!=r['midi'] or r['time']-l['time']>.6
            or not (l.get('soloReview') or n.get('soloReview'))):continue
        string=l['string']
        fret=n['midi']-song['tuning'][string-1]-song['capo']
        if not 1<=fret<=24-song['capo'] or not 0<abs(fret-l['fret'])<=3:continue
        if abs(fret-l['fret'])>=abs(n['fret']-l['fret']):continue
        if abs(fret+song['capo']-n.get('handCenter',fret+song['capo']))>4:continue
        if free(notes,n,string):
            n.update(soloFrom=[n['string'],n['fret']],string=string,fret=fret)


def legato(n,b,x,raw):
    kind=n.get('soloReview')
    if kind not in ('hammer','pull') or n.get('technique'):return
    if not valid_link(n,b,kind):
        n['soloLinkReview']=n.pop('soloReview')
        return
    if abs(n['end']-b['time'])>.035 or n.get('letRing'):return
    body,pre,floor,rise,noise,burst=_attack(x,b['time'])
    u,v,w,attack,treble,transient=_attack(raw,b['time'])
    if (abs(body-pre)>4 or min(body,pre)-floor>3.6 or rise>4.2 or burst>5
        or noise>-30 or attack>4.5 or min(u,v)-w>4 or transient>5 or treble>-25):return
    if _motion(x,n,b)!=kind:return
    n.update(technique=n.pop('soloReview'),soloLegato=True)


def bend(n,t,y,ok):
    if n['end']-t[-1]>.04 or n.get('soloMotion')!='hold' or not n.get('bend') or ok.mean()<.8:return
    h=n['bend'][-1][1]
    if h<.5 or np.ptp(y[:4])>.45 or abs(np.median(y[-6:])-h)>.3:return
    # Compare fits on the same reliable samples, leaving the release untouched.
    pos=60*(t-n['time'])/(n['end']-n['time'])
    def error(points):
        fit=np.interp(pos,*zip(*points))
        return float(np.mean(abs(fit[ok]-y[ok])))
    old=error(n['bend'])
    choices=[]
    for a in range(0,35,2):
        for b in range(a+5,min(55,a+30),2):
            pts=[[0,0]]+([[a,0]] if a else [])+[[b,h],[60,h]]
            choices.append((error(pts),pts))
    new,points=min(choices)
    n['soloBendFit']=[round(old*100,1),round(min(new,old)*100,1)]
    if new<old:n['bend']=points


def modulation(n,end,x):
    if not n['fret'] or end-n['time']<.23:return
    base=n['midi']
    t=np.arange(n['time']+.016,min(n['time']+3,end)-.012,.008)
    f,q,db,_=contour(x,t,base-2,base+3).T
    ok=(q>.45)&(db>max(-62,db.max()-22))
    y=gaussian_filter1d(median_filter(f-base,3),1.)
    if n.get('technique')=='bend':
        bend(n,t,y,ok)
        return
    if n.get('technique') not in (None,'vibrato') or len(t)<32:return
    best=None
    # Fit several periods locally so a straight attack won't hide delayed vibrato.
    for lag in range(14,31):
        size=2*lag+3
        if len(y)<size:continue
        phase=np.arange(size)*2*np.pi/lag
        basis=np.column_stack([np.ones(size),np.sin(phase),np.cos(phase)])
        windows=np.lib.stride_tricks.sliding_window_view(y,size)[::2]
        good=np.lib.stride_tricks.sliding_window_view(ok,size)[::2]
        coeff=windows@np.linalg.pinv(basis).T
        amp=np.hypot(coeff[:,1],coeff[:,2])
        err=np.std(windows-coeff@basis.T,axis=1)
        valid=(good.mean(axis=1)>.91)&(amp>.115)&(amp<.51)&(abs(coeff[:,0])<.34)&(err<amp*.49)
        for j in np.flatnonzero(valid):
            z=windows[j]
            if min(np.ptp(z[:lag]),np.ptp(z[lag:2*lag]))<.18:continue
            score=float(1-err[j]/amp[j])
            if best is None or score>best[0]:best=(score,lag,j,float(amp[j]))
    if best:
        score,lag,j,amp=best
        # Check the fundamental separately with a longer FFT window.
        size=2*lag+3
        centers=np.rint(t[j*2:j*2+size]*RATE).astype(int)
        idx=(centers[:,None]+np.arange(-550,550)).clip(0,len(x)-1)
        v=abs(np.fft.rfft(x[idx]*np.hanning(1100),8192))
        k=440*2**((base-69)/12)*8192/RATE
        lo=round(k*.95)
        bins=lo+np.argmax(v[:,lo:round(k*1.05)+1],axis=1)
        support=v[np.arange(size),bins]/np.maximum(v.max(axis=1),1e-8)
        if np.std(bins)<.2 or np.median(support)<.32:return
        if np.corrcoef(bins,y[j*2:j*2+size])[0,1]<.72:return
        n.update(soloRate=round(125/lag,1),soloDepth=round(amp*100),soloDelay=round(float(t[j*2]-n['time']),3))
        if not n.get('technique') and not n.get('soloReview') and score>.62:
            n['technique']='vibrato'
        elif not n.get('technique'):n['soloVibReview']=True


def refine(song,audio,target):
    x=_decode(str(audio),allow_silence=True)
    raw=_decode(str(target),allow_silence=True) if audio!=target else x
    positions(song,x,raw)
    notes=song['notes']
    for i,n in enumerate(notes):
        b=notes[i+1] if i+1<len(notes) else None
        modulation(n,min(n['end'],b['time']) if b else n['end'],x)
        if b:legato(n,b,x,raw)
    song['soloAnalysis'].update(version=4,refingered=sum('soloFrom' in n or 'soloJump' in n for n in notes),
        legato=sum(bool(n.get('soloLegato')) for n in notes))
