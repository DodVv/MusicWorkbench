// Review hints for a workbench solo. Never rewrite a pitch or count these as errors.
export function reviewFlags(record) {
  const flags=new Map();
  if (!record.workbench || record.tracks) return flags;
  const notes=record.notes;
  for(let i=0;i<notes.length;i++) {
    const n=notes[i],a=notes[i-1],b=notes[i+1];
    if(n.manual)continue;
    const why=[...(n.soloIssues||[])];
    if(n.soloQuality==='low'&&!why.length)why.push('音高证据不足，建议优先复听');
    if(n.soloRecovered)why.push('补回的快音，请复听起音和时值');
    if(n.soloGestureReview)why.push(n.soloGestureReview);
    if(n.soloMotion==='steps')why.push('检测到中间品位和落点，请核对滑音');
    if(n.soloReview)why.push('疑似'+({slide:'滑音',hammer:'击弦',pull:'勾弦'}[n.soloReview]||'连奏')+'，请复听确认');
    if(n.soloRate)why.push('音高周期变化约 '+n.soloRate+' Hz'+(n.soloDepth?'，幅度约 ±'+n.soloDepth+' 音分，起音后 '+Math.round(n.soloDelay*1000)+' 毫秒处检测到':''));
    if(n.soloVibReview)why.push('疑似揉弦，请复听');
    if(n.soloLegato)why.push('自动标记'+(n.technique==='hammer'?'击弦':'勾弦')+'，请核对拨弦声');
    if(n.soloLinkReview)why.push('连奏候选与当前弦品或时值不符，请核对');
    if(n.soloFrom)why.push('同弦指法优化，原为 '+n.soloFrom[0]+' 弦 '+n.soloFrom[1]+' 品');
    if(n.soloJump)why.push('疑似大跳，原为 MIDI '+n.soloJump[0]+'，请复听修正后的音高');
    if(n.soloBendFit)why.push('推弦曲线平均偏差约 '+n.soloBendFit[1]+' 音分');
    if(missingPartials(record.notes,n,n).length)why.push('疑似泛音已合并，核对是否弹了双音');
    if(n.soloOriginal!=null)why.push('八度已下调，请与吉他轨核对');
    else if(n.soloMeasured!=null)why.push('基频与识别音高相差八度');
    if(n.soloRetimed)why.push('快句起音已细分');
    if(n.soloCollision)why.push('起音间隔过短，请核对节奏');
    if(Number.isFinite(n.confidence) && n.confidence<.55)why.push('起音或延音较弱');
    if(n.technique==='bend')why.push('核对推弦幅度及是否回落');
    else if(n.technique==='vibrato'||n.vibrato)why.push('核对揉弦');
    else if(n.technique==='slide')why.push('核对滑音起止品');
    if(n.handCenter!=null && Math.abs(n.fret+(record.capo||0)-n.handCenter)>4)why.push('与手部把位提示相距较远');
    if(a&&b && n.time-a.time>.045 && n.time-a.time<.25 && b.time-n.time>.045 && b.time-n.time<.25 &&
       Math.abs(a.midi-b.midi)<=4 && Math.abs(Math.abs(n.midi-a.midi)-12)<=2)why.push('快速乐句中出现八度跳进');
    if([a,b].some(other=>other&&other.tick===n.tick&&[12,19,24].includes(n.midi-other.midi)))why.push('与低音同时起音，留意泛音');
    if(why.length)flags.set(i,why.join(' · '));
  }
  return flags;
}

// These marks only affect this version in the current browser. No recording,
// filename, or notation is written to browser storage.
export function reviewProgress(id,flags) {
  const key='wb-review-v1/'+id;
  const done=new Set();
  if(flags.size)try{
    const prior=JSON.parse(localStorage.getItem(key)||'[]');
    if(Array.isArray(prior))for(const index of prior)if(flags.has(index))done.add(index);
  }catch{}
  return {
    done,
    change(index){
      if(index===null)done.clear();
      else if(flags.has(index)){
        if(done.has(index))done.delete(index);
        else done.add(index);
      }
      try{
        if(done.size)localStorage.setItem(key,JSON.stringify([...done]));
        else localStorage.removeItem(key);
        return true;
      }catch{return false;}
    }
  };
}

// Only offer a high note if it is still absent at this attack. The original
// detector pitch survives a merge, but its string and timing are proposals.
export function missingPartials(notes,n,original) {
  if(!original?.soloPartials?.length||n.midi!==original.midi)return [];
  return [...new Set(original.soloPartials)].filter(midi=>Number.isInteger(midi)&&
    [12,19,24].includes(midi-n.midi)&&!notes.some(a=>a.tick===n.tick&&a.midi===midi));
}

// Offer only free strings at the same pitch. Reserve the fretted note for a bend.
export function alternatives(part,n,clock) {
  const nut=part.neckZones?.find(([a,b])=>clock.time(n.tick)>=a&&clock.time(n.tick)<b)?.[2]??part.capo;
  return part.tuning.map((pitch,i)=>({string:i+1,fret:n.midi-pitch-part.capo}))
    .filter(x=>x.string!==n.string && x.fret+part.capo>=nut+(n.technique==='bend'?1:0) &&
      x.fret+part.capo<=(part.maxFret??24) && !part.notes.some(a=>a.id!==n.id&&a.string===x.string&&
        n.tick<a.tick+a.ticks&&n.tick+n.ticks>a.tick));
}
