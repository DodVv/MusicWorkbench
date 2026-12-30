"""Track rectified fret lanes and visible left-hand contact regions, not finger identities."""
import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import find_peaks
from .solo_v4 import free


def anchor(frame, best, scale, top):
    fit, strip, shear, direction, _ = best
    if fit.score < 16 or not .035 <= fit.exponent <= .085 or len(fit.wires)<10 or strip.width<22:
        return
    depth = int(strip.width)
    roi = strip.rectify(frame, shear, depth)[:,::direction]
    y = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    light = np.median(y[int(.7*depth):int(1.3*depth)],axis=0)
    last=fit.wires[-1]
    step=fit.wires[-1]-fit.wires[-2]
    axis=np.arange(len(light))
    interior=light[(axis>last-7*step)&(axis<last)]
    if not len(interior):return
    base=np.median(interior)
    if not 34<base<183:return
    body=gaussian_filter1d((light>max(166,base+44)).astype(float),max(1,step*.30))
    idx=np.flatnonzero((axis>last-4*step)&(axis<last+7*step)&(body>.7))
    if not len(idx):return
    border=int(idx[0])
    # Scale in fractional frets from the contact between dark wood and pickguard.
    rate=fit.exponent
    radius=step/np.expm1(rate)
    def wire(k):return last-radius*np.expm1(-rate*k)
    if border>=last+radius:return
    edge=-np.log1p((last-border)/radius)/rate
    stop=round(edge-.55)
    origin=stop-22
    nut=False
    candidates=[]
    for num in range(20,25):
        loc=wire(stop-num)
        span=wire(stop-num+1)-loc
        if loc<.7*span or loc+span>=len(light):continue
        k=round(loc)
        r=max(2,round(span*.22))
        left=np.median(light[k-3*r:k-r])
        right=np.median(light[k+r:k+3*r])
        stripe=np.max(light[k-r:k+r])
        if left-right>10 and stripe-right>39:
            candidates.append((stripe+left-2*right-9*abs(22-num),num))
    if candidates:
        origin=stop-max(candidates)[1]
        nut=True
    # Map original video coordinates to one standard width per fret.
    x=wire(origin+np.arange(0,21,.0625))
    u=x-strip.radius if direction>0 else strip.radius-1-x
    center=strip.center[None,:]+u[:,None]*strip.axis
    normal=(strip.normal+strip.axis*shear)*depth
    center=center/scale+[0.,top]
    normal=normal/scale
    return center.astype('f'),normal.astype('f'),nut


def read_hand(frame, geom):
    center,normal,nut=geom
    xy=center[None,:,:]+np.arange(-20,40)[:,None,None]*normal/40
    roi=cv2.remap(frame,xy.astype('f'),None,cv2.INTER_LINEAR)
    y,cr,cb=cv2.split(cv2.cvtColor(roi,cv2.COLOR_BGR2YCrCb))
    base=np.median(y[:31][y[:31]>20]) if (y[:31]>20).any() else 0
    if not 33<base<195:return
    mask=((y>max(base+24,106))&(cr>132)&(cb<133)&(y<253)).astype('uint8')
    mask=cv2.morphologyEx(mask,cv2.MORPH_OPEN,np.ones((3,3),'uint8'))
    # A finger enters across the lower edge and interrupts the string texture.
    contact=mask[16:36].mean(axis=0)
    below=mask[36:57].mean(axis=0)
    signal=gaussian_filter1d(contact,2.2)*gaussian_filter1d(below,4.)
    signal[:5]=0
    signal[-9:]=0
    peaks=find_peaks(signal,distance=10,height=.105,prominence=.042)[0]
    if not len(peaks):return
    k=peaks[signal[peaks].argmax()]
    if signal[k]<.18 or any(signal[j]>.58*signal[k] and abs(k-j)>78 for j in peaks):return
    z=np.arange(len(signal))
    w=signal*(abs(z-k)<56)
    pos=np.average(z/16+.4,weights=w)
    tips=[round(float(j/16+.4),1) for j in peaks if abs(j-k)<56 and signal[j]>=.29*signal[k]]
    return round(float(pos),2),tips,round(float(signal[k]),2),bool(nut)


def follow(before,after,geom):
    center,normal,nut=geom
    pts=(center[12::7,None,:]+normal*np.array([-.45,-.2,.0,.26,.45])[:,None]).reshape(-1,2).astype('f')
    dst,ok,err=cv2.calcOpticalFlowPyrLK(before,after,pts,None,winSize=(17,17),maxLevel=3)
    if dst is None:return
    use=(ok.ravel()>0)&(err.ravel()<20)
    if use.sum()<16:return
    matrix,good=cv2.estimateAffinePartial2D(pts[use],dst[use],ransacReprojThreshold=2.6)
    if matrix is None or good.sum()<15 or good.mean()<.42:return
    board=pts[use][good.ravel()>0]
    if np.linalg.norm(np.ptp(board,axis=0))<np.linalg.norm(center[-1]-center[0])*.32:return
    rot=matrix[:,:2].T
    if not .91<np.linalg.norm(rot[0])<1.10:return
    return (center@rot+matrix[:,2]).astype('f'),(normal@rot).astype('f'),nut


def track(path,anchors,progress):
    if not anchors:return []
    cap=cv2.VideoCapture(str(path))
    obs=[]
    try:
        fps=cap.get(cv2.CAP_PROP_FPS)
        if not 0<fps<1000:return []
        centers=sorted(anchors)
        cur=-1
        for i,k in enumerate(centers):
            progress(i/len(centers),'正在追踪指板与左手接触区域')
            first=max(0,k-round(.54*fps),1+(centers[i-1]+k)//2 if i else 0)
            last=min(k+round(.54*fps),(centers[i+1]+k)//2 if i+1<len(centers) else k+round(.54*fps))
            step=max(1,round(fps/12))
            frames={}
            for j in range(first,last+1):
                if (j-k)%step:continue
                if j-cur>70:
                    if not cap.set(cv2.CAP_PROP_POS_FRAMES,j):return sorted(obs)
                else:
                    for _ in range(cur+1,j):cap.grab()
                ok,f=cap.read()
                cur=j
                if ok:frames[j]=f
            if k not in frames:continue
            for direction in (-1,1):
                geom=anchors[k]
                prev=None
                for j in range(k,first-1 if direction<0 else last+1,step*direction):
                    if j not in frames:break
                    f=frames[j]
                    gray=cv2.cvtColor(f,cv2.COLOR_BGR2GRAY)
                    if prev is not None:
                        geom=follow(prev,gray,geom)
                        if geom is None:break
                    prev=gray
                    if direction<0 and j==k:continue
                    hand=read_hand(f,geom)
                    if hand:obs.append((round(j/fps,4),*hand,k))
    finally:
        cap.release()
    return sorted(obs)


def fuse(song,obs):
    notes=song['notes']
    stats=song['soloAnalysis']
    stats.update(version=5,trackedFrames=len(obs),visualNotes=0,visualMoves=0)
    if not obs or song.get('hand') is not None:return
    times=np.array([v[0] for v in obs])
    capo=song['capo']
    for i,n in enumerate(notes):
        t=n['time']+min(.048,(n['end']-n['time'])/2)
        a,b=np.searchsorted(times,[t-.16,t+.16])
        group=obs[a:b]
        if len(group)<2:continue
        near=min(group,key=lambda v:abs(v[0]-t))
        if abs(near[0]-t)>.078:continue
        stable=[v for v in group if abs(v[1]-near[1])<=1.55]
        if len(stable)<2:continue
        pos=round(float(np.median([v[1] for v in stable])),1)
        tips=near[2]
        n['soloVision']=dict(center=pos,tips=tips,frames=len(stable),nut=near[4],time=near[0])
        stats['visualNotes']+=1
        if i==0 or i+1==len(notes) or len(stable)<3 or near[3]<.26:continue
        l,r=notes[i-1],notes[i+1]
        if any(q.get(key) for q in (l,n,r) for key in
               ('manual','manualPosition','letRing','technique','soloReview','soloLinkReview','soloFrom','soloJump','soloMoved')):continue
        if not l['tick']<n['tick']<r['tick'] or n['fret']==0:continue
        if abs(n['fret']+capo-pos)<3.4:continue
        options=[]
        for j,base in enumerate(song['tuning'],1):
            f=n['midi']-capo-base
            if j==n['string'] or not 1<=f<=24-capo or abs(f+capo-pos)>1.85:continue
            if sum(any(abs(f+capo-z)<1.4 for z in v[2]) for v in stable)<3:continue
            if not free(notes,n,j):continue
            def cost(string,fret):
                return sum(abs(fret-q['fret'])+.75*abs(string-q['string']) for q in (l,r))
            gain=cost(n['string'],n['fret'])-cost(j,f)
            if gain>=0 and abs(f+capo-n.get('handCenter',pos))<=3.8:
                options.append((gain,j,f))
        if options:
            _,j,f=max(options)
            n.update(soloMoved=[n['string'],n['fret']],string=j,fret=f)
            stats['visualMoves']+=1

    # Jointly move short adjacent runs only if both pitches are supported
    # and the outer neighbors remain reachable. Never split a linked pair.
    for i in range(1,len(notes)-2):
        l,a,b,r=notes[i-1:i+3]
        va,vb=a.get('soloVision'),b.get('soloVision')
        if not va or not vb or not va['nut'] or not vb['nut']:continue
        if (va['frames']+vb['frames']<6 or abs(va['center']-vb['center'])>1.3
            or a['string']!=b['string'] or r['time']-l['time']>.53):continue
        if not l['tick']<a['tick']<b['tick']<r['tick']:continue
        if any(q.get(key) for q in (l,a,b,r) for key in
               ('manual','manualPosition','letRing','technique','soloReview','soloLinkReview','soloFrom','soloJump','soloMoved')):continue
        for j,base in enumerate(song['tuning'],1):
            if j==a['string']:continue
            fa,fb=(q['midi']-base-capo for q in (a,b))
            if max(abs(l['fret']-fa),abs(r['fret']-fb),abs(fa-fb))>3:continue
            if any(not 1<=f<=24-capo or abs(q['fret']+capo-v['center'])<3.5 or
                   abs(f+capo-v['center'])>1.55 or min(abs(f+capo-z) for z in v['tips'])>1.25
                   or not free(notes,q,j) for q,v,f in ((a,va,fa),(b,vb,fb))):continue
            for q,f in ((a,fa),(b,fb)):
                q.update(soloMoved=[q['string'],q['fret']],string=j,fret=f)
            stats['visualMoves']+=2
            break
