"""Bounded re-transcription of selected bars into a separate version."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from . import editor
from .timeline import Timeline
from .pipeline import analyze,stage
from .techniques import valid_link
from .solo_v7 import audit


def merge(song,part,first,last,offset,removed=()):
    line=Timeline(song)
    left,right=(first-1)*line.bar,last*line.bar
    original=song['notes']
    keep=[n for n in original if n['tick']<left or n['tick']>=right or n.get('manual') or n.get('manualPosition')]
    if any(n['tick']<left<n['tick']+n['ticks'] and n.get('technique') in ('hammer','pull','slide') for n in keep):
        raise ValueError('有跨小节的连奏，请包含前一小节再试。')
    # A short excerpt lacks context. Keep the full-take attack if its
    # independent pitch measurements agree and the excerpt offers no
    # corroborated alternative at the same instant.
    supported=[]
    fresh=part['notes']
    def votes(n):
        return sum(m==n['midi'] for m in n.get('soloVotes',{}).values())
    for n in original:
        if not left<=n['tick']<right or n.get('manual') or n.get('manualPosition'):continue
        if votes(n)<2 or n.get('soloConflict'):continue
        rivals=[m for m in fresh if abs(m['time']+offset-n['time'])<.045 and m['midi']!=n['midi']
                and votes(m)>=2 and m['confidence']>n['confidence']+.08]
        if not rivals:supported.append(n)
    keep.extend(supported)
    selected=[]
    for n in part['notes']:
        t=offset+n['time']
        end=min(song['duration'],offset+n['end'])
        if not line.seconds(left)<=t<(line.seconds(right) if last<song['bars'] else song['duration']):continue
        tick=round(line.tick(t)/30)*30
        if any(abs(n['midi']-m['midi'])==0 and (abs(t-m['time'])<.052 or tick==m['tick'])
               for m in [*supported,*removed]):continue
        if any(q.get('manual') and abs(q['time']-t)<.055 for q in keep):continue
        stop=min(right,round(line.tick(end)/30)*30)
        if not left<=tick<right or end<=t:continue
        stop=max(tick+30,stop)
        if any((m['string']==n['string'] or m.get('manual')) and
               (m['tick']<stop and tick<m['tick']+m['ticks'] or m['time']<end and t<m['end'])
               for m in keep+selected):continue
        n.update(time=round(t,5),end=round(end,5),tick=tick,ticks=stop-tick,soloGrid=30)
        if n.get('soloVision'):n['soloVision']['time']=round(n['soloVision']['time']+offset,4)
        selected.append(n)
    if (not selected and not supported) or len(selected)+len(supported)<.60*(len(original)-len(keep)+len(supported)):
        raise ValueError('可靠音符过少，已保留原谱。请扩大选区。')
    result=sorted(keep+selected,key=lambda n:(n['tick'],n['time']))
    lanes={}
    ids={id(n) for n in selected}
    for n in reversed(result):
        nxt=lanes.get(n['string'])
        tech=n.get('technique')
        if tech in ('hammer','pull','slide') and (not nxt or not valid_link(n,nxt,tech)):
            if id(n) not in ids:raise ValueError('选区边界切断了已有技法，请扩大选区。')
            n.pop('technique',None)
            n.pop('soloLegato',None)
        lanes[n['string']]=n
    song['notes']=result
    stats=song['soloAnalysis']
    stats.update(lastRange=[first,last],lastCount=len(selected)+len(supported),protectedCount=len(supported),rangeCrepe=part['soloAnalysis']['crepe'],
        legato=sum(bool(n.get('soloLegato')) for n in result),
        refingered=sum('soloFrom' in n or 'soloJump' in n for n in result))
    audit(song)


def revise(source,folder,request,report):
    report(.005,'核对选区及手工修改')
    song=json.loads((source/'song.json').read_text('utf8'))
    if not song.get('workbench') or song.get('tracks') or not song.get('soloAnalysis'):
        raise ValueError('请在工作台打开单音 Solo 工程。')
    first,last=request.first,request.last
    if not 1<=first<=last<=song['bars'] or last-first>=8:
        raise ValueError('请选择连续的 1 到 8 小节。')
    line=Timeline(song)
    draft=request.draft
    if any(k!='guitar1' for k in draft.parts):raise ValueError('请选择吉他轨。')
    changes=draft.parts.get('guitar1',[])
    removed=[song['notes'][c.index] for c in changes if c.remove and c.index<len(song['notes'])]
    editor._update(song,changes,line)
    if 'guitar1' in draft.programs:song['program']=draft.programs['guitar1']
    song['notationKey']=draft.key
    start=max(0,line.seconds((first-1)*line.bar)-1.1)
    end=min(song['duration'],line.seconds(last*line.bar)+1.1)
    if end-start>45 or end-start<1:raise ValueError('请调整选区长度。')
    with TemporaryDirectory(dir=folder) as tmp:
        tmp=Path(tmp)
        subprocess.run(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','file','-ss',str(start),
                        '-i',str(source/'guitar1.wav'),'-t',str(end-start),'-c:a','pcm_s24le',str(tmp/'guitar1.wav')],
                       check=True,timeout=40)
        part=analyze(source/'source.mp4',tmp,title='选区',report=stage(report,.02,.82),
                     start=start,end=end,origin=song['workbench'],tuning=song['tuningName'],
                     meter=song['meter'],capo=song['capo'],hand=song.get('hand'),
                     bpm=song['soloAnalysis'].get('initialBpm',song['bpm']),lead=True,analysis_only=True)
        merge(song,part,first,last,start,removed)
    report(.51,'保留原时间轴并导出新版本')
    for name in ['source.mp4','guitar1.wav',*(f.name for f in source.glob('recording.*'))]:
        try:os.link(source/name,folder/name)
        except OSError:shutil.copyfile(source/name,folder/name)
    song.update(parent=source.name,family=song.get('family',source.name),edited=True,
                version=song.get('version',0)+1,title=song['title'][:86]+f' · 重扒 {first}–{last} 小节')
    editor.publish(song,folder,report)
