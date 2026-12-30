// Draw observed pitches only inside the requested note. Missing or doubtful
// frames create gaps. Dashed orange is the current notation, not another estimate.
function renderTrace(box,data,note,fullLength) {
  const relative=data.points.map(([t,midi])=>[t,Number.isFinite(midi)?midi-note.midi:null]);
  const valid=relative.filter(([,v])=>v!==null);
  if (valid.length<2) {
    box.textContent='没有足够稳定的单音。请复听，或尝试另一条音轨。';
    return;
  }
  const offsets=valid.map(p=>p[1]).sort((a,b)=>a-b);
  const center=offsets[Math.floor(offsets.length/2)];
  const x=t=>24+171*t/data.duration, y=v=>9+11.5*(4-v);
  let d='',last=null;
  for (const [t,v] of relative) {
    if(v===null||v < -2 || v > 4){last=null;continue;}
    const op=last===null||Math.abs(last-v)>1.2?'M':'L';
    d+=op+x(t).toFixed(2)+' '+y(v).toFixed(2);
    last=v;
  }
  const target=note.bend||[[0,0],[60,0]];
  const ref=target.map(([where,v],i)=>(i?'L':'M')+x(fullLength*Number(where)/60).toFixed(2)+' '+y(Number(v)).toFixed(2)).join('');
  const grid=[4,2,0,-2].map(v=>'<path d="M24 '+y(v)+'H195"/><text x="17" y="'+(y(v)+3)+'">'+(v>0?'+':'')+v+'</text>').join('');
  const message=Math.abs(center)>4?'主音高偏离谱面较大，请核对八度或是否混入其他乐器。':
    '相对谱音中位数 '+(center>0?'+':'')+center.toFixed(2)+' 半音';
  box.innerHTML='<div class="traceLabels"><span>录音估计</span><span>谱面标注</span></div>'+
    '<svg viewBox="0 0 201 97" role="img" aria-label="相对当前谱面音高的变化，单位为半音">'+
    '<g stroke="#37504e" fill="none">'+grid+'</g>'+
    '<path fill="none" stroke="#ffb076" stroke-dasharray="4 3" stroke-width="1.6" d="'+ref+'"/>'+
    '<path fill="none" stroke="#7de3cf" stroke-width="1.7" stroke-linejoin="round" d="'+d+'"/>'+
    '<text x="24" y="94">0 s</text><text x="195" y="94" text-anchor="end">'+data.duration.toFixed(2)+' s</text></svg>'+
    '<div>'+message+'</div><div class="traceHelp">'+(fullLength>6?'仅显示前 6 秒。':'')+'空白表示证据不足或超出显示范围。</div>';
}

export function traceControl(api,url,clock,record) {
  const cached=new Map();
  let shown=null;
  return function attach(section,note,original){
    const begin=original?.time??clock.time(note.tick);
    const end=Math.min(original?.end??clock.time(note.tick+note.ticks),record.duration);
    const key=begin.toFixed(5)+'/'+end.toFixed(5);
    const button=document.createElement('button');
    button.id='edTrace';
    button.textContent='音高曲线';
    button.setAttribute('aria-controls','edTracePlot');
    const box=document.createElement('div');
    box.id='edTracePlot';
    box.className='edTrace';
    box.setAttribute('aria-live','polite');
    const buttons=section.querySelector('.reviewBtns');
    buttons.append(button);
    buttons.after(box);
    async function refresh(){
      const open=shown===note.id;
      button.setAttribute('aria-expanded',open);
      box.hidden=!open;
      if(!open)return;
      box.textContent='正在读取所选片段…';
      try{
        if(!cached.has(key)){
          if(cached.size>=32)cached.delete(cached.keys().next().value);
          cached.set(key,api(url+'/analysis/pitch?start='+begin.toFixed(5)+'&end='+end.toFixed(5)));
        }
        const data=await cached.get(key);
        if(box.isConnected&&!box.hidden)renderTrace(box,data,note,end-begin);
      }catch(error){
        cached.delete(key);
        box.textContent=error.message;
      }
    }
    button.onclick=()=>{shown=shown===note.id?null:note.id;refresh()};
    refresh();
  }
}
