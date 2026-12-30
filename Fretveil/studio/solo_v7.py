"""Score checks and confidence tiers; always keep the original audio timestamps."""
from collections import Counter
from .techniques import valid_link
from .solo_v4 import free


def suppress(notes,tuning,capo):
    # A separate high lead can sound over a sustained lower voice. Only correct
    # isolated weak octave excursions supported by all three independent checks.
    for a,n,b in zip(notes,notes[1:],notes[2:]):
        if not n.get('soloHarmonic') or n['confidence']>=.52:continue
        m=n['soloConflict']
        if n['midi']-m!=12 or n['soloVotes']['peak']!=m:continue
        if any(q.get(k) for q in (a,n,b) for k in
               ('technique','manual','manualPosition','soloReview','letRing','soloMoved','soloJump')):continue
        if not a['time']<n['time']<b['time'] or b['time']-a['time']>.45:continue
        if max(abs(q['midi']-m) for q in (a,b))>4 or m in (a['midi'],b['midi']):continue
        candidates=[]
        for j,base in enumerate(tuning,1):
            f=m-base-capo
            if not 1<=f<=24-capo or not free(notes,n,j):continue
            if abs(f+capo-n.get('soloVision',{}).get('center',f+capo))>3:continue
            cost=max(abs(f-q['fret']) for q in (a,b))
            if cost<=3:candidates.append((cost,j,f))
        if candidates:
            _,j,f=min(candidates)
            n.update(soloOriginal=n['midi'],midi=m,string=j,fret=f)
            n.pop('soloConflict',None)
            n.pop('soloHarmonic',None)


def audit(song):
    notes=song['notes']
    stats=song['soloAnalysis']
    lanes={}
    counts=Counter()
    for n in notes:
        prev=lanes.get(n['string'])
        if n['ticks']<=0 or n['end']<=n['time'] or not 0<=n['fret']<=24-song['capo'] or (
           n['midi']!=song['tuning'][n['string']-1]+song['capo']+n['fret']):
            raise ValueError('存在无效弦品或时值，请检查调弦和选区。')
        lanes[n['string']]=n
        issues=[]
        if prev and prev['tick']+prev['ticks']>n['tick']:issues.append('同弦时值重叠')
        if prev and prev.get('technique') in ('slide','hammer','pull') and not valid_link(prev,n,prev['technique']):
            issues.append('技法连接中断')
        v=n.get('soloVision')
        votes=n.get('soloVotes',{})
        matches=sum(value==n['midi'] for value in votes.values())
        if n.get('soloConflict'):
            issues.append(('可能混入泛音或伴奏' if n.get('soloHarmonic') else '音高有分歧')+'，候选 MIDI '+str(n['soloConflict']))
        gap=abs(v['center']-n['fret']-song['capo']) if v and n['fret'] else None
        if gap is not None and gap>3.5:issues.append('手部区域与当前品位相距较远')
        if n.get('soloMoved'):issues.append('按左手区域调整指法，请复核')
        if n.get('soloEnsemble'):issues.append('多路检测补音，请复核起音')
        if n.get('manual'):
            quality='manual'
            issues=[]
        elif n.get('soloConflict') or (n.get('confidence',0)<.45 and matches==0) or '同弦时值重叠' in issues:
            quality='low'
        elif (matches>=2 and gap is not None and gap<=2 and not issues
              and not n.get('soloGestureReview') and not n.get('soloReview') and n['confidence']>=.5):
            quality='high'
        else:quality='check'
        n.update(soloQuality=quality,soloIssues=issues)
        counts[quality]+=1
    stats.update(version=7,quality=dict(counts),
                 visualMoves=sum('soloMoved' in n for n in notes),
                 visualNotes=sum('soloVision' in n for n in notes),
                 extraAttacks=sum('soloEnsemble' in n for n in notes),
                 conflicts=sum('soloConflict' in n for n in notes),
                 harmonicReviews=sum('soloHarmonic' in n for n in notes),
                 consensus=sum(sum(m==n['midi'] for m in n.get('soloVotes',{}).values())>=2 for n in notes))
