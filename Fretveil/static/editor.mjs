import {Sequence,limits,label} from './sequence.mjs'
import {programFor,soundChoices,sounds} from './instruments.mjs'
import {Listen} from './listen.mjs'
import {traceControl} from './pitch-trace.mjs?v=1'
import {localized,labelEditor} from './workbench-ui.mjs?v=2'
import {reviewFlags,alternatives,missingPartials,reviewProgress} from './solo-review.mjs?v=7'
import {page} from './music-view.mjs'
import {keys} from './jianpu.mjs'

const $=id=>document.getElementById(id)
const esc=s=>String(s).replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';')
const icon=name=>`<svg class="ic" aria-hidden="true"><use href="/icons.svg#${name}"></use></svg>`
const button=(id,name,hint,text='')=>`<button class="plain ${text?'':'icon'}" id="ed${id}" aria-label="${hint}" title="${hint}">${icon(name)}${text}</button>`
const options=(list,k)=>list.map(([a,b])=>`<option value="${a}" ${String(a)===String(k)?'selected':''}>${esc(b)}</option>`).join('')
const choice=(id,name,values,k)=>`<select id="ed${id}" title="${name}" aria-label="${name}">${options(values,k)}</select>`
const gmFamilies=['Pianos','Chromatic percussion','Organs','Guitars','Bass','Strings','Ensemble','Brass',
  'Reeds','Pipes','Synth leads','Synth pads','Synth effects','World','Percussion','Sound effects']
function soundMenu(part,bank){
  const choices=soundChoices(part,bank)
  const selected=programFor(part)
  if(part.kind==='drums'||!bank)return options(choices,selected)
  const groups=new Map()
  for(const [key,name] of choices){
    const group=sounds[part.kind]?.some(([k])=>key===k)?'Suggested':gmFamilies[key>>3]
    if(!groups.has(group))groups.set(group,[])
    groups.get(group).push([key,name])
  }
  return [...groups].map(([title,items])=>`<optgroup label="${title}">${options(items,selected)}</optgroup>`).join('')
}
const clamp=(x,low,high)=>Math.min(high,Math.max(low,x))
const beats=n=>+(n/480).toFixed(4)
const on=(id,fn)=>$('ed'+id).onclick=fn
const pressed=(id,b)=>$('ed'+id).setAttribute('aria-pressed',!!b)

export async function openEditor({record,id,part,tick,key,numbered,api,notify,close,saved,toMixer,preferTime=false,enableTrace=false}){
  const tr=record.workbench?localized:value=>value
  const url='projects/'+id, draft=await api(url+'/draft')
  const seq=new Sequence(record,draft)
  const flags=reviewFlags(record)
  const review=reviewProgress(id,flags)
  const pending=(p,n)=>n===p.original[n.index]&&flags.has(n.index)&&!review.done.has(n.index)
  const trace=enableTrace&&record.workbench?traceControl(api,url,seq.clock,record):null
  let phrase=null
  function stopPhrase(){
    phrase=null
    if($('edPhrase')){$('edPhrase').textContent='选音循环';pressed('Phrase',false)}
  }
  const restored=!!draft.revision
  let cursor=restored&&!preferTime?draft.tick:tick
  if(!restored)seq.focus(part)
  if(restored)key=draft.key??key
  let format=numbered?'简谱':seq.part.tuning.length?'Tab':'Sheet'
  const modes=record.workbench
    ? [['original','原录音','完整录音'],['stem',record.workbench.track==='original'?'原声 WAV':record.workbench.experimental?'声像轨':'吉他轨',record.workbench.label+' · 实际音频'],
       ['solo','谱面试听','用乐器音色演奏当前谱面']]
    : [['original',record.midiSource?'Saved':'Original','Source recording'],['mix','Score','All edited parts'],['solo','Solo','Current edited part']]
  const node=document.createElement('section')
  node.id='editor'
  node.setAttribute('aria-label','Score editor')
  node.innerHTML=`
    <div class="edHeader">
      ${button('Back','chevron-left','Back to studio')}
      <div class="edName"><strong>Score editor</strong><span>${esc(record.title)}</span></div>
      <div class="spacer"></div><span id="edStatus" role="status">No changes</span>
      ${button('History','history','Versions and drafts','<span>Versions</span>')}
      <button class="primary" id="edSave">${icon('save')}Save<span>&nbsp;version</span></button>
    </div>
    <div class="edBar edPlayback">
      ${choice('Part','Instrument',seq.parts.map(t=>[t.id,t.name]),seq.part.id)}
      <div class="switch" id="edViews"><button id="edTab">Tab</button><button id="edSheet">Sheet</button><button id="edNum">简谱</button></div>
      ${choice('Key','Key of 1',keys.map((n,i)=>[i,'1 = '+n]),key)}
      <div class="spacer"></div>
      <div class="edTransport">
        ${button('Prev','skip-back','Previous bar')}${button('Play','play','Play or pause (Space)')}${button('Next','skip-forward','Next bar')}
        ${button('Loop','repeat','Loop displayed bars')}
        <label class="edTime">Bar <input type="number" id="edBar" min="1" max="${seq.bars}" aria-label="Jump to bar"> / ${seq.bars}</label>
      </div>
      <div class="spacer"></div>
      <div class="switch" id="edModes">${modes.map(([v,n,t])=>`<button data-mode="${v}" title="${esc(t)}">${n}</button>`).join('')}</div>
      ${choice('Speed','Playback speed',[.5,.75,1,1.25].map(n=>[n,n+'×']),1)}
    </div>
    <div class="edSpace">
      <div class="edMain">
        <div class="edBar edActions">
          ${button('Select','mouse-pointer-2','Select and move notes (V)')}${button('Draw','pencil-line','Draw a note (P)')}
          <i></i>${button('Undo','undo-2','Undo (⌘Z)')}${button('Redo','redo-2','Redo (⇧⌘Z)')}
          <i></i>${button('Copy','copy','Copy selection (⌘C)')}${button('Paste','clipboard-paste','Paste at cursor (⌘V)')}${button('Delete','trash-2','Delete selection')}
          <div class="spacer"></div>
          <label>Grid ${choice('Grid','Snap grid',[[480,'1/4'],[240,'1/8'],[160,'1/8 T'],[120,'1/16'],[60,'1/32'],[1,'Off']],120)}</label>
          ${button('Quantize','grid-2x2','Quantize starts and lengths (Q)','Quantize')}
          <i></i>${button('Less','minus','Show more bars')}${button('More','plus','Show fewer bars')}
        </div>
        <div id="edPage"><div id="edPaper"></div><div id="edScale"></div><div id="edGridArea" tabindex="0" aria-label="Editable piano roll"></div><div id="edLine"></div></div>
      </div>
      <aside id="edPanel"></aside>
    </div>
    <div class="edFooter"><span id="edHint"></span><span class="spacer"></span><span id="edBank" title="Local instrument library">Loading sounds…</span><span>${record.bpm} BPM　 ${record.meter}/4</span>${button('Help','circle-help','Editor shortcuts')}</div>
    <audio id="edAudio" preload="auto" src="/api/${url}/${record.workbench?'guitar1.wav':'source.mp4'}"></audio>
    <dialog id="edDialog"></dialog>`
  if(record.workbench){
    node.classList.add('wbEditor')
    if(toMixer){
      const back=document.createElement('button')
      back.id='edMixer'
      back.textContent='分轨台'
      back.className='plain'
      back.title='保存草稿并返回分轨台'
      node.querySelector('#edBack').after(back)
    }
    labelEditor(node)
  }
  document.body.append(node)
  document.body.classList.add('writing')
  $('studio').inert=document.querySelector('header').inert=true
  const media=$('edAudio'), listen=new Listen(seq,media,notify,text=>{
    $('edBank').textContent=text
    if($('edSound'))$('edSound').innerHTML=soundMenu(seq.part,listen.presets)
  })
  const panel=$('edPanel'), area=$('edGridArea'), paper=$('edPaper'), scale=$('edScale'), box=$('edPage'), dialog=$('edDialog')
  let grid=120, draw=false, loop=false, bars=Math.max(1,Math.min(3,Math.floor(box.clientWidth/(seq.meter*88))))
  let layout, first=0,frame,timer,revision=draft.revision,dirty=false,sending,busy=false,drag,disposed=false
  if(record.workbench&&record.soloAnalysis?.fastAttacks){
    grid=60
    $('edGrid').value='60'
  }
  const snap=x=>Math.round(x/grid)*grid
  const barOf=t=>Math.floor(Math.max(0,t)/seq.bar)
  const step=()=>grid===1?30:grid
  const visible=()=>seq.part.notes.filter(n=>n.tick>=layout.start&&n.tick<layout.end)
  let resumeOnLoad=false
  function mode(v){
    const source=v==='stem'?'guitar1.wav':v==='original'?'source.mp4':null
    if(source&&!media.getAttribute('src').endsWith('/'+source)){
      resumeOnLoad=resumeOnLoad||!media.paused||playRequested
      playRequested=false
      media.pause()
      media.src='/api/'+url+'/'+source
      media.load()
    }
    listen.mode=v==='stem'?'original':v
    listen.reset()
    for(const b of node.querySelectorAll('[data-mode]'))b.setAttribute('aria-pressed',b.dataset.mode===v)
  }
  function data(){
    return {parts:seq.changes(),programs:seq.programs(),tick:Math.round(cursor),part:seq.part.id,key,revision}
  }
  const status=text=>$('edStatus').textContent=tr(text)
  async function persist(){
    clearTimeout(timer)
    if(sending)await sending
    if(!dirty||disposed)return
    dirty=false
    const body=data()
    status('Saving draft…')
    sending=api(url+'/draft','PUT',body).then(r=>{
      revision=r.revision
      status(revision?'Draft saved':'No changes')
    }).catch(e=>{
      dirty=true
      status('Draft not saved')
      throw e
    }).finally(()=>sending=null)
    await sending
  }
  function queue(){
    dirty=true
    status('Saving draft…')
    clearTimeout(timer)
    timer=setTimeout(()=>persist().catch(e=>notify(tr(e.message))),270)
  }
  function leave(){
    if(disposed)return
    disposed=true
    document.removeEventListener('keydown',keyboard,true)
    window.removeEventListener('beforeunload',unload)
    document.removeEventListener('visibilitychange',background)
    observer.disconnect()
    clearTimeout(timer)
    media.pause()
    cancelAnimationFrame(frame)
    listen.destroy()
    media.removeAttribute('src')
    media.load()
    node.remove()
    document.body.classList.remove('writing')
    $('studio').inert=document.querySelector('header').inert=false
  }
  function unload(e){
    if(dirty||sending){e.preventDefault();e.returnValue=''}
  }
  function background(){if(document.hidden)persist().catch(e=>notify(tr(e.message)))}
  window.addEventListener('beforeunload',unload)
  document.addEventListener('visibilitychange',background)
  function modal(title,html){
    media.pause()
    dialog.innerHTML=`<div class="row"><h2>${title}</h2>${button('Dismiss','x','Close dialog')}</div>${html}`
    on('Dismiss',()=>dialog.close())
    if(record.workbench)labelEditor(dialog)
    dialog.showModal()
  }
  async function exit(target){
    media.pause()
    try{
      await persist()
      leave()
      await close(target,seq.part.id,seq.clock.time(cursor),format,key,revision)
    }catch(e){notify(tr(e.message))}
  }
  on('Back',()=>exit())
  if($('edMixer'))on('Mixer',async()=>{
    if(busy||disposed)return
    media.pause()
    $('edMixer').disabled=true
    try{
      await persist()
      if(!disposed)toMixer(seq.clock.time(cursor))
    }catch(e){
      if(!disposed)$('edMixer').disabled=false
      notify('草稿未保存，仍停留在编辑器。'+tr(e.message))
    }
  })
  on('History',async()=>{
    try{
      await persist()
      const library=await api('studio')
      const family=library.projects.filter(p=>p.family===(record.family||id))
      modal('Versions',`<p>Open any version to continue from it. Drafts stay with their original version.</p>
        ${family.map(p=>`<button data-version="${p.id}" class="edVersion" ${p.id===id?'disabled':''}>
          <b>${esc(p.title)}</b><small>${p.id===id?'Current · ':''}${p.draft?'Draft · ':''}${new Date(p.created*1000).toLocaleString()}</small></button>`).join('')}
        ${revision?'<div class="actions"><button class="danger" id="edDiscard">Discard draft</button></div>':''}`)
      for(const b of dialog.querySelectorAll('[data-version]'))b.onclick=()=>exit(b.dataset.version)
      if(revision)on('Discard',()=>{
        modal('Discard this draft?',`<p>All saved versions will remain available.</p><div class="actions"><button id="edDiscardNow" class="danger">Discard changes</button></div>`)
        on('DiscardNow',async()=>{
          try{await api(url+'/draft','PUT',{parts:{},revision});revision='';await exit(id)}
          catch(e){notify(tr(e.message));dialog.close()}
        })
      })
    }catch(e){notify(tr(e.message))}
  })
  on('Save',()=>{
    if(busy)return
    const suffix=' · v'+((record.version||0)+2)
    const title=record.title.replace(/ · v\d+$/,'').slice(0,120-suffix.length).replace(/[\uD800-\uDBFF]$/,'')+suffix
    const download=record.workbench?'<label>保存后导出<select id="edDownload"><option value="">仅保存新版本</option>'+
      '<option value="gp">Guitar Pro (.gp)</option><option value="gp5">Guitar Pro 5 (.gp5)</option>'+
      '<option value="scoreMidi">MIDI (.mid)</option><option value="scorePdf">PDF (.pdf)</option></select></label>':''
    modal('Save a version',`<form id="edForm"><label>Version name<input id="edTitle" maxlength="120" value="${esc(title)}" required></label>
      <p>Save all parts together. Open Export in the studio for MIDI, Guitar Pro and PDF files.</p>
      ${download}<p class="danger" role="alert" id="edError"></p>
      <div class="actions"><button id="edConfirm" class="primary">Save version</button></div></form>`)
    $('edForm').onsubmit=async e=>{
      e.preventDefault()
      if(busy)return
      busy=true
      const output=$('edDownload')?.value
      if($('edDownload'))$('edDownload').disabled=true
      $('edConfirm').disabled=true
      $('edDismiss').hidden=true
      dialog.oncancel=e=>e.preventDefault()
      try{
        await persist().catch(()=>{}) // Explicit branch saves also work after a draft conflict.
        const task=await api(url+'/versions','POST',{...data(),title:$('edTitle').value})
        for(;;){
          const s=await api('status/'+task.id)
          if(s.state==='done')break
          if(s.state!=='working')throw Error(s.message)
          $('edConfirm').textContent=tr(s.message)
          await new Promise(r=>setTimeout(r,280))
        }
        leave()
        await saved(task.id,seq.part.id,seq.clock.time(cursor),format,key,output)
      }catch(e){
        if(disposed){notify(tr(e.message));return}
        if($('edDownload'))$('edDownload').disabled=false
        $('edConfirm').disabled=false
        $('edDismiss').hidden=false
        dialog.oncancel=null
        $('edConfirm').textContent=tr('Save version')
        $('edError').textContent=tr(e.message)
        busy=false
      }
    }
  })
  on('Help',()=>modal('Score editor',(record.workbench?'<p>原录音、所选吉他轨和谱面试听共用同一时间轴。可减速试听并在下方修正音符。用「保存版本」另存后再导出。</p>':'')+`<p>Choose a note on the score or piano roll. Drag it to change pitch and timing, or pull its right edge to change the hold. Double-click empty space in the roll to add a note.</p>
    <p>Drag a box to select a phrase. Shift-click to toggle notes. Click the ruler to place the cursor, then paste or play.</p>
    <h3>Shortcuts</h3><p>Space · Play or pause<br>V / P · Select or draw<br>↑ ↓ · Transpose by a semitone (Shift for octave)<br>← → · Move by the grid step<br>Q · Quantize starts and lengths<br>Delete · Remove notes<br>⌘ / Ctrl + A, C, V, Z · Select all, copy, paste, undo<br>Shift + ⌘ / Ctrl + Z · Redo<br>⌘ / Ctrl + S · Save version</p>
    <p>Use Part sound to audition a different instrument. Save a version to keep the choice in MIDI. Original plays the source. Score plays the edited ensemble. Solo plays just this part. Drafts are stored locally. Save a version to export changes.</p>`))
  function setCursor(t,move=true){
    cursor=clamp(Math.round(t),0,Math.min(seq.last-1,seq.bars*seq.bar-1))
    if(move){
      if(phrase&&(cursor<phrase.start||cursor>=phrase.end))stopPhrase()
      media.currentTime=seq.clock.time(cursor)
      listen.reset()
    }
    if(!layout||cursor<layout.start||cursor>=layout.end){
      first=Math.floor(barOf(cursor)/bars)*bars
      render(true)
    }
    drawLine()
  }
  function drawLine(){
    if(!layout)return
    const dx=layout.x(cursor)
    if(format==='简谱'&&layout.highlight!==Math.floor(cursor/30)){
      layout.highlight=Math.floor(cursor/30)
      const active=new Set(seq.part.notes.filter(n=>n.tick<=cursor&&n.tick+n.ticks>cursor).map(n=>n.id))
      for(const g of paper.querySelectorAll('[data-n]'))g.classList.toggle('sounding',active.has(+g.dataset.n))
    }
    $('edLine').style.left=dx-area.scrollLeft+'px'
    $('edLine').hidden=dx<area.scrollLeft||dx>area.scrollLeft+box.clientWidth
    if(document.activeElement!==$('edBar'))$('edBar').value=barOf(cursor)+1
  }
  function playback(){
    if(media.paused||disposed)return
    const t=seq.clock.tick(media.currentTime)
    if(phrase&&t>=phrase.end)setCursor(phrase.start)
    else if(loop&&t>=layout.end)setCursor(layout.start)
    else setCursor(t,false)
    const x=layout.x(cursor)
    if(x<area.scrollLeft||x>area.scrollLeft+area.clientWidth-5)area.scrollLeft=Math.max(0,x-90)
    listen.step()
    frame=requestAnimationFrame(playback)
  }
  media.onplay=()=>{cancelAnimationFrame(frame);$('edPlay').innerHTML=icon('pause');playback()}
  media.onpause=()=>{cancelAnimationFrame(frame);listen.reset();$('edPlay').innerHTML=icon('play')}
  media.onwaiting=media.onseeking=()=>{if(!media.paused)listen.reset()}
  media.onended=()=>{setCursor(phrase?.start??(loop?layout.start:0));if(loop||phrase)toggle()}
  let playRequested=false
  async function toggle(){
    if(resumeOnLoad){resumeOnLoad=false;return}
    if(!media.paused){media.pause();return}
    if(playRequested){playRequested=false;return}
    playRequested=true
    listen.enable()
    if(listen.mode!=='original'&&!await listen.ready){playRequested=false;return}
    if(!playRequested||disposed)return
    playRequested=false
    listen.reset()
    media.play().catch(e=>{if(!disposed&&e.name!=='AbortError')notify(tr('Playback unavailable. Reopen the project.'))})
  }
  on('Play',toggle)
  on('Loop',()=>{stopPhrase();loop=!loop;pressed('Loop',loop)})
  on('Prev',()=>setCursor((barOf(cursor)-1)*seq.bar))
  on('Next',()=>setCursor((barOf(cursor)+1)*seq.bar))
  $('edBar').onchange=e=>{setCursor((clamp(+e.target.value,1,seq.bars)-1)*seq.bar);e.target.blur();drawLine()}
  $('edSpeed').onchange=e=>{media.playbackRate=Number(e.target.value);listen.reset()}
  for(const b of node.querySelectorAll('[data-mode]'))b.onclick=()=>{listen.enable();mode(b.dataset.mode)}
  mode(record.workbench?'stem':'solo')
  function tools(v){
    draw=v
    pressed('Draw',v);pressed('Select',!v)
    area.classList.toggle('drawing',v)
    if(record.workbench){
      $('edHint').textContent=v?'点击空白格添加音符。':'拖动调整音高与时值，黄色虚线标出建议听辨的位置。'
      return
    }
    $('edHint').textContent=v?'Click an empty cell to write a note.':'Drag notes to move · Pull the right edge to resize · Drag a box to select'
  }
  on('Draw',()=>tools(true))
  on('Select',()=>tools(false))
  tools(false)
  function render(center=false){
    const p=seq.part
    if(format==='Tab'&&!p.tuning.length || p.kind==='drums')format='Sheet'
    $('edTab').hidden=!p.tuning.length
    $('edNum').hidden=p.kind==='drums'
    $('edKey').hidden=format!=='简谱'
    $('edPart').value=p.id
    pressed('Tab',format==='Tab');pressed('Sheet',format==='Sheet');pressed('Num',format==='简谱')
    $('edMore').disabled=bars<=1
    $('edLess').disabled=bars>=Math.min(8,seq.bars)
    layout=page(seq,record,first*seq.bar,bars,box.clientWidth,format,key)
    const left=area.scrollLeft
    paper.innerHTML=layout.paper
    box.style.setProperty('--ed-paper',paper.clientHeight+'px')
    area.innerHTML=layout.roll
    scale.innerHTML=layout.ruler
    area.scrollLeft=scale.scrollLeft=paper.scrollLeft=center?Math.max(0,layout.x(cursor)-area.clientWidth*.45):left
    if(format==='简谱')paper.scrollTop=0
    selection()
    if(center){
      const ns=visible()
      const m=ns.length?ns.reduce((v,n)=>v+n.midi,0)/ns.length:p.kind==='drums'?43:p.kind==='bass'?36:60
      area.scrollTop=layout.top(m)-area.clientHeight/2
    }
    drawLine()
  }
  area.onscroll=()=>{
    scale.scrollLeft=area.scrollLeft
    if(format!=='简谱')paper.scrollLeft=area.scrollLeft
    drawLine()
  }
  paper.onscroll=()=>{if(format!=='简谱')area.scrollLeft=paper.scrollLeft}
  for(const [b,f] of [['Sheet','Sheet'],['Tab','Tab'],['Num','简谱']])on(b,()=>{format=f;render()})
  $('edKey').onchange=e=>{key=+e.target.value;render();if(revision)queue()}
  $('edGrid').onchange=e=>grid=+e.target.value
  $('edPart').onchange=e=>{
    stopPhrase()
    seq.focus(e.target.value)
    if(format!=='简谱')format=seq.part.tuning.length?'Tab':'Sheet'
    listen.reset()
    render(true)
  }
  for(const [id,by] of [['More',-1],['Less',1]])on(id,()=>{
    bars+=by
    first=Math.floor(barOf(cursor)/bars)*bars
    render(true)
  })
  function selection(){
    if(phrase&&(seq.selected.size!==1||!seq.selected.has(phrase.id)))stopPhrase()
    const marked=new Set(flags.size?seq.part.notes.filter(n=>pending(seq.part,n)).map(n=>n.id):[])
    const levels=new Map(seq.part.notes.map(n=>[n.id,n!==seq.part.original[n.index]||review.done.has(n.index)?'manual':record.notes[n.index]?.soloQuality]))
    for(const el of node.querySelectorAll('[data-n]')){
      if(record.soloAnalysis?.version>=7)el.dataset.level=levels.get(+el.dataset.n)||''
      el.classList.toggle('picked',seq.selected.has(+el.dataset.n))
      el.classList.toggle('edCheckNote',marked.has(+el.dataset.n))
    }
    $('edUndo').disabled=!seq.past.length
    $('edRedo').disabled=!seq.future.length
    $('edPaste').disabled=!seq.clip.length
    for(const id of ['Copy','Delete','Quantize'])$('ed'+id).disabled=!seq.selected.size
    inspect()
  }
  function change(fn,follow=true){
    try{
      if(fn()===false)return
      stopPhrase()
      listen.reset()
      const notes=seq.picked
      if(follow&&notes.length){
        const n=notes[0]
        setCursor(n.tick)
        if(layout.top(n.midi)<area.scrollTop||layout.top(n.midi)>area.scrollTop+area.clientHeight-layout.row)
          area.scrollTop=layout.top(n.midi)-area.clientHeight/2
        listen.tap(notes)
      }
      render()
      queue()
    }catch(e){notify(tr(e.message));render()}
  }
  const alter=(cb,follow=true)=>change(()=>seq.change(cb),follow)
  function rangeDialog(){
    const chosen=seq.picked.map(n=>barOf(n.tick)+1)
    const first=Math.min(record.bars,chosen.length?Math.min(...chosen):barOf(cursor)+1)
    const last=Math.min(record.bars,chosen.length?Math.max(...chosen):first)
    modal('局部重新扒谱',`<form id="edRangeForm">
      <p>按当前谱的小节定位，使用原视频和已分离吉他轨。选区内重新识别，保留手改音符与选区外内容。结果另存版本，原稿保留。</p>
      <div class="edFields"><label>从第几小节<input required id="edFirstBar" type="number" min="1" max="${record.bars}" value="${first}"></label>
      <label>到第几小节<input required id="edLastBar" type="number" min="1" max="${record.bars}" value="${last}"></label></div>
      <p id="edRangeStatus" role="status">一次 1–8 小节，包含起止两端。</p>
      <div class="actions"><button type="button" id="edRangeCancel" hidden>取消任务</button><button id="edRangeRun" class="primary">重扒并另存</button></div></form>`)
    const status=$('edRangeStatus'),run=$('edRangeRun'),cancel=$('edRangeCancel')
    $('edRangeForm').onsubmit=async e=>{
      e.preventDefault()
      if(busy)return
      const first=+$('edFirstBar').value,last=+$('edLastBar').value
      if(first>last||last-first>=8){status.textContent='请选择连续的 1 到 8 小节。';return}
      busy=true
      run.disabled=$('edFirstBar').disabled=$('edLastBar').disabled=$('edDismiss').hidden=true
      dialog.oncancel=e=>e.preventDefault()
      try{
        await persist()
        status.textContent='准备吉他轨…'
        const task=await api(url+'/solo-range','POST',{draft:data(),first,last})
        cancel.hidden=false
        cancel.onclick=async()=>{
          try{await api('status/'+task.id,'DELETE');cancel.disabled=true;status.textContent='正在取消…'}
          catch{status.textContent='取消请求失败，可重试。'}
        }
        for(;;){
          const result=await api('status/'+task.id)
          if(result.state==='done')break
          if(result.state==='cancelled')throw Error('已取消，原谱和草稿已保留。')
          if(result.state==='error')throw Error(result.message)
          status.textContent=result.state==='cancelling'?'正在取消…':Math.round(result.progress*100)+'% · '+tr(result.message)
          await new Promise(resolve=>setTimeout(resolve,420))
        }
        leave()
        await saved(task.id,seq.part.id,seq.clock.time((first-1)*seq.bar),format,key,'')
      }catch(error){
        if(disposed){notify(error.message);return}
        status.textContent=/Not Found|Method Not Allowed/i.test(error.message)?'请先保存工作并重启工作台，启用 V7 服务。':tr(error.message)
        cancel.hidden=true
        cancel.disabled=run.disabled=$('edFirstBar').disabled=$('edLastBar').disabled=$('edDismiss').hidden=busy=false
        dialog.oncancel=null
      }
    }
  }
  function reviewPanel(p,n,single){
    if(!record.workbench||record.tracks)return
    const candidates=p.notes.filter(note=>pending(p,note))
    const selected=single&&n===p.original[n.index]
    const reason=selected?flags.get(n.index):null
    const checked=reason&&review.done.has(n.index)
    const original=selected?record.notes[n.index]:null
    const sourceStart=single?((record.clipStart||0)+(original?.time??seq.clock.time(n.tick))):null
    const analysis=record.soloAnalysis
    const info=[]
    if(record.inputPeakDb < -42)info.push('输入峰值 '+record.inputPeakDb+' dBFS，音轨偏弱，请先复听。')
    if(analysis){
      info.push(analysis.checked?'单音 Solo · '+analysis.checked+' 组起音有稳定基频证据。':'单音 Solo · 缺少稳定的基频证据，保留原识别音高。')
      if(analysis.version>=7){
        info.push('V7 · '+(analysis.crepe?'CREPE + YIN':'YIN 备用模式')+' · '+analysis.visualNotes+' 个音有左手参考，'+analysis.conflicts+' 处音高分歧。')
        if(analysis.lastRange)info.push('已重扒第 '+analysis.lastRange.join('–')+' 小节，保留 '+(analysis.protectedCount||0)+' 个多路音高一致的音。')
      }else if(analysis.version>=4)info.push('Solo V4 · 调整 '+analysis.refingered+' 处弦品，标注 '+analysis.legato+' 处击勾弦。')
      if(analysis.version>=3){
        if(analysis.recovered||analysis.extraAttacks)info.push('补回 '+((analysis.recovered||0)+(analysis.extraAttacks||0))+' 个快音，其中多路核对新增 '+(analysis.extraAttacks||0)+' 个。')
        if(analysis.motionReviews)info.push('有 '+analysis.motionReviews+' 处推弦或滑音需要确认。')
        if(analysis.initialBpm===record.bpm*2)info.push('按隔拍重音从 '+analysis.initialBpm+' 调整为 '+record.bpm+' BPM。')
      }
      if(analysis.version>=2)info.push('主旋律筛选 · 排除 '+(analysis.filtered||0)+' 个候选，可能遗漏双音。')
      if(analysis.partials)info.push('合并 '+analysis.partials+' 个泛音候选。')
      if(analysis.octaves)info.push('调整 '+analysis.octaves+' 个八度。')
      if(analysis.fastAttacks)info.push('细分 '+analysis.fastAttacks+' 个快句起音。')
    }
    const summary=info.join('')
    const vis=original?.soloVision,votes=original?.soloVotes
    const level=checked||single&&!original||original?.manual?'manual':original?.soloQuality
    const evidence=[]
    if(analysis?.version>=7){
      evidence.push(single?({high:'音画相符',check:'需核对',low:'优先复听',manual:'已核对或手改'}[level]||'待复听'):'绿 · 音画相符　黄 · 待核对　红 · 优先听　蓝 · 手改或已核对')
      if(vis)evidence.push('左手约 '+vis.center+' 品 · '+vis.frames+' 帧，接触区域 '+vis.tips.join(' / ')+' 品'+(vis.nut?'':'（估算）'))
      if(votes)evidence.push('MIDI · CREPE '+(votes.crepe??'—')+' / YIN '+(votes.yin??'—')+' / 主峰 '+(votes.peak??'—'))
      if(original?.soloMoved)evidence.push('原指法 '+original.soloMoved[0]+' 弦 '+original.soloMoved[1]+' 品')
    }
    const index=single?p.notes.indexOf(n):-1
    const priority=candidates.find(note=>note!==n&&record.notes[note.index]?.soloQuality==='low'&&note.tick>=cursor)||candidates.find(note=>note!==n&&record.notes[note.index]?.soloQuality==='low')
    const next=index>=0?p.notes.slice(index+1).find(note=>pending(p,note))||candidates[0]:
      candidates.find(note=>note.tick>=cursor)||candidates[0]
    const partials=single?missingPartials(p.notes,n,record.notes[n.index]):[]
    const links=['hammer','pull','slide']
    const linked=single && (links.includes(n.technique)||p.notes.some(a=>a.string===n.string&&a.tick+a.ticks===n.tick&&links.includes(a.technique)))
    const options=single&&!linked?alternatives(p,n,seq.clock):[]
    const section=document.createElement('div')
    section.className='edReview'
    const count=candidates.length
    section.innerHTML='<div class="reviewHead"><strong>独奏校谱</strong><span>'+(count?count+' 处待听':flags.size?'暂无待听':'逐音试听')+'</span></div>'+
      (evidence.length?'<div class="edEvidence" data-level="'+esc(level||'')+'">'+evidence.map(esc).join('<br>')+'</div>':'')+
      (single?'<div class="reviewTime">原录音 '+sourceStart.toFixed(3)+' 秒 · 第 '+(barOf(n.tick)+1)+' 小节</div>':'')+
      '<p>'+(reason?(checked?'已核对 · ':'')+esc(reason):single?(n.string+' 弦 · '+n.fret+' 品'):'点选音符，可循环试听或更换同音指法。')+'</p>'+
      (!single&&summary?'<p>'+esc(summary)+'</p>':'')+
      (original?.soloOriginal!=null&&original.soloOriginal!==n.midi?'<button id="edOriginalPitch">恢复原识别音 '+esc(label(p,original.soloOriginal))+'</button>':'')+
      (partials.length?'<div class="reviewPartials">'+partials.map(midi=>
        '<button data-partial="'+midi+'" title="按所选音符的起点与时值补回高音，仍可调整或撤销">补回候选高音 '+esc(label(p,midi))+'</button>').join('')+'</div>':'')+
      '<div class="reviewBtns">'+(analysis?'<button id="edRange">局部重扒</button>':'')+(next&&next!==n?'<button id="edFlag" title="下一处待听音符（N）">下一处</button>':'')+
      (priority&&priority!==next?'<button id="edUrgent">优先疑点</button>':'')+
      (reason?'<button id="edChecked" title="仅记录此版本的听辨进度（K）" aria-pressed="'+Boolean(checked)+'">'+(checked?'重标待听':'已核对')+'</button>':'')+
      (!single&&review.done.size?'<button id="edResetReview" title="重新标出已核对的疑点">重置核对</button>':'')+
      (single?'<button id="edPhrase" aria-pressed="'+Boolean(phrase)+'">'+(phrase?'结束循环':'选音循环')+'</button>':'')+'</div>'+
      (options.length?'<div class="reviewChoices"><span>同音换弦</span>'+options.map(x=>
        '<button title="音高不变，调整指法" data-fingering="'+x.string+'">'+x.string+'弦'+x.fret+'品</button>').join('')+'</div>':'')
    panel.prepend(section)
    if($('edRange'))on('Range',rangeDialog)
    if(single&&trace)trace(section,n,original)
    if($('edOriginalPitch'))on('OriginalPitch',()=>alter(m=>({...m,midi:original.soloOriginal})))
    for(const b of section.querySelectorAll('[data-partial]'))b.onclick=()=>{
      const midi=Number(b.dataset.partial)
      if(!missingPartials(p.notes,n,record.notes[n.index]).includes(midi))return
      change(()=>seq.add(n.tick,midi,n.ticks,{velocity:n.velocity}))
    }
    function mark(index){
      if(!review.change(index))notify('浏览器无法保存进度，本次打开期间仍可核对。')
      selection()
    }
    if(reason)on('Checked',()=>mark(n.index))
    if($('edResetReview'))on('ResetReview',()=>mark(null))
    if($('edUrgent'))on('Urgent',()=>goReview(priority))
    if($('edFlag'))on('Flag',()=>goReview(next))
    function goReview(next){
      const repeat=phrase&&!media.paused
      stopPhrase()
      playRequested=false
      resumeOnLoad=false
      media.pause()
      seq.selected=new Set([next.id])
      setCursor(next.tick)
      render(true)
      area.scrollTop=layout.top(next.midi)-area.clientHeight/2
      panel.scrollTop=0
      if(repeat)$('edPhrase')?.click()
    }
    if(single)on('Phrase',()=>{
      if(phrase){stopPhrase();playRequested=false;resumeOnLoad=false;media.pause();inspect();return}
      loop=false
      pressed('Loop',false)
      const begin=Math.max(0,(original?.time??seq.clock.time(n.tick))-.28)
      const end=Math.min(record.duration,Math.max(begin+.7,(original?.end??seq.clock.time(n.tick+n.ticks))+.32))
      phrase={start:seq.clock.tick(begin),end:seq.clock.tick(end),id:n.id}
      setCursor(phrase.start)
      if(media.paused&&!resumeOnLoad&&!playRequested)toggle()
      inspect()
    })
    for(const b of section.querySelectorAll('[data-fingering]'))b.onclick=()=>{
      const x=options.find(item=>item.string===Number(b.dataset.fingering))
      if(x)alter(m=>({...m,...x}))
    }
  }
  function inspect(){
    const p=seq.part,notes=seq.picked,n=notes[0],single=notes.length===1
    const field=(id,title,val,min,max,step=1)=>`<label>${title}<input id="ed${id}" type="number" value="${val}" min="${min}" max="${max}" step="${step}"></label>`
    const select=(id,title,entries,value)=>`<label>${title}${choice(id,title,entries,value)}</label>`
    const [lo,hi]=limits(p)
    const pitchList=Array.from({length:hi-lo+1},(_,i)=>[lo+i,label(p,lo+i)+' · '+(lo+i)])
    const list=[['','Normal'],['bend','Bend'],['hammer','Hammer-on'],['pull','Pull-off'],['slide','Slide'],['vibrato','Vibrato'],['palmMute','Palm mute']]
    const initial=programFor({...p,program:p.initial})
    panel.innerHTML=`<div class="edEyebrow">${n?'Selection':'Inspector'}</div>
      <div class="edPitch">${single?esc(label(p,n.midi)):n?notes.length+' notes':esc(p.name)}</div>
      <small>${n?'Bar '+(barOf(n.tick)+1)+' · Beat '+beats(n.tick%seq.bar+480):p.notes.length+' notes'}</small>
      <div class="edFields">
        <label>Part sound<select id="edSound" title="Part sound" aria-label="Part sound">${soundMenu(p,listen.presets)}</select></label>
        ${!n?'<p>Select a note in either view to edit pitch, timing and dynamics.</p>':''}
        ${single?select('Pitch',p.kind==='drums'?'Drum':'Pitch',pitchList,n.midi):''}
        ${single?field('Start','Beat in bar',beats(n.tick%seq.bar+480),1,seq.meter+1,'any'):''}
        ${n?field('Length','Length · beats',beats(n.ticks),.002,seq.end/480,'any')+field('Velocity','Velocity',n.velocity,1,127):''}
        ${single&&p.kind==='keys'?select('Hand','Hand',[[0,'Right'],[1,'Left']],n.hand??+(n.midi<60)):''}
        ${single&&p.tuning.length?select('String','String',p.tuning.map((m,i)=>[i+1,(i+1)+' · '+label(p,m)]),n.string)+
          field('Fret','Fret',n.fret,0,(p.maxFret??24)-p.capo)+select('Tech','Technique',list,n.technique||''):''}
        ${single&&n.bend?select('Bend','Bend · semitones',Array.from({length:8},(_,j)=>[(j+1)/2,(j+1)/2]),Math.max(...n.bend.map(b=>b[1])))+
          '<label class="edCheck"><input id="edRelease" type="checkbox" '+(n.bend.at(-1)[1]===0?'checked':'')+'>Release</label>':''}
        ${single&&p.tuning.length?'<label class="edCheck"><input id="edRing" type="checkbox" '+(n.letRing?'checked':'')+'>Let ring</label>':''}
      </div>
      ${n?`<div class="edMoves"><span>${p.kind==='drums'?'Drum key':'Transpose'}</span>${button('Down','minus','Down one semitone')}${button('Up','plus','Up one semitone')}</div>
        <div class="edMoves"><span>Shift by grid</span>${button('Left','chevron-left','Move left')}${button('Right','chevron-right','Move right')}</div>`:''}
      <button id="edAll" class="plain">Select all in view</button>`
    if(record.workbench)labelEditor(panel)
    reviewPanel(p,n,single)
    $('edSound').onchange=e=>{
      const value=Number(e.target.value)
      change(()=>seq.sound(value===initial?p.initial:value),false)
      const demo=p.kind==='drums'?[{midi:36},{midi:42},{midi:38}]:[{midi:p.kind==='bass'?40:64}]
      listen.tap(notes.length?notes:demo)
    }
    on('All',()=>{seq.selected=new Set(visible().map(n=>n.id));selection()})
    if(!n)return
    const edit=(id,fn)=>{
      const input=$('ed'+id)
      if(input)input.onchange=()=>{
        if(input.value===''||!input.checkValidity()){notify(tr('Check the value and range.'));inspect();return}
        alter(m=>fn(m,input.type==='checkbox'?input.checked:Number(input.value)))
      }
    }
    edit('Pitch',(m,v)=>({...m,midi:v}))
    edit('Start',(m,v)=>({...m,tick:barOf(m.tick)*seq.bar+Math.round((v-1)*480)}))
    edit('Length',(m,v)=>({...m,ticks:Math.round(v*480)}))
    edit('Velocity',(m,v)=>({...m,velocity:v}))
    edit('Hand',(m,v)=>({...m,hand:v}))
    edit('String',(m,v)=>{
      const fret=m.midi-p.tuning[v-1]-p.capo
      if(fret<0||fret+p.capo>(p.maxFret??24))throw Error('This pitch cannot be played on that string.')
      return {...m,string:v,fret}
    })
    edit('Fret',(m,v)=>({...m,fret:v,midi:p.tuning[m.string-1]+p.capo+v}))
    edit('Ring',(m,v)=>({...m,letRing:v,technique:v&&m.technique==='palmMute'?'':m.technique}))
    const bend=(m,v,r)=>({...m,bend:r?[[0,0],[20,v],[40,v],[60,0]]:[[0,0],[26,v],[60,v]]})
    edit('Bend',(m,v)=>bend(m,v,$('edRelease').checked))
    edit('Release',(m,v)=>bend(m,+$('edBend').value,v))
    if($('edTech'))$('edTech').onchange=e=>alter(m=>{
      const t=e.target.value
      const next=p.notes.find(a=>a.string===m.string&&a.tick>m.tick)
      const d=next?.fret-m.fret
      const valid={slide:d!==0&&m.fret>0&&next?.fret>0,hammer:d>0&&(d<=5||!m.fret),pull:d<0&&(d>=-5||!next?.fret)}
      if(Object.hasOwn(valid,t)){
        if(!valid[t])throw Error('Choose a compatible next fret on the same string.')
        m.ticks=next.tick-m.tick
      }
      m.technique=t;m.bend=null;m.vibrato=false
      if(t==='palmMute')m.letRing=false
      return t==='bend'?bend(m,2,false):m
    })
    for(const [id,amount] of [['Down',-1],['Up',1]])on(id,()=>transpose(amount))
    for(const [id,amount] of [['Left',-1],['Right',1]])on(id,()=>move(amount*step()))
  }
  const transpose=by=>alter(n=>({...n,midi:n.midi+by}))
  const move=dt=>alter(n=>({...n,tick:n.tick+dt}))
  const copy=()=>{try{seq.copy();selection();notify(seq.clip.length+' notes copied')}catch(e){notify(tr(e.message))}}
  on('Copy',copy)
  on('Paste',()=>change(()=>seq.paste(snap(cursor))))
  on('Undo',()=>change(()=>seq.undo()))
  on('Redo',()=>change(()=>seq.undo(true)))
  on('Delete',()=>alter(()=>null))
  on('Quantize',()=>{
    if(grid===1){notify('Choose a grid to quantize.');return}
    alter(n=>({...n,tick:snap(n.tick),ticks:Math.max(grid,snap(n.ticks))}))
  })
  function pick(id,multi){
    const n=seq.part.notes.find(v=>v.id===id)
    if(!n)return
    if(multi&&seq.selected.has(id))seq.selected.delete(id)
    else{
      if(!multi)seq.selected.clear()
      seq.selected.add(id)
    }
    setCursor(Math.max(layout.start,n.tick))
    listen.tap([n])
    selection()
  }
  paper.onclick=e=>{
    const el=e.target.closest('[data-n]')
    if(!el)return
    pick(+el.dataset.n,e.shiftKey||e.metaKey||e.ctrlKey)
    const n=seq.part.notes.find(n=>n.id===+el.dataset.n)
    if(n)area.scrollTop=layout.top(n.midi)-area.clientHeight/2
  }
  const pos=e=>{
    const r=area.getBoundingClientRect()
    return {x:e.clientX-r.left+area.scrollLeft,y:e.clientY-r.top+area.scrollTop}
  }
  const gridAt=x=>clamp(snap(layout.tick(x)),layout.start,layout.end-1)
  const pitchAt=y=>clamp(layout.hi-Math.floor(y/layout.row),...limits(seq.part))
  scale.onpointerdown=e=>setCursor(gridAt(pos(e).x))
  function add({x,y}){
    const tick=gridAt(x)
    change(()=>seq.add(tick,pitchAt(y),Math.max(1,Math.min(grid===1?120:grid,seq.end-tick))))
  }
  area.ondblclick=e=>{
    if(!draw&&!e.target.closest('[data-n]')&&pos(e).x>=layout.left)add(pos(e))
  }
  area.onpointerdown=e=>{
    if(e.button!==0||!e.isPrimary)return
    const a=pos(e)
    if(a.x<layout.left){listen.tap([{midi:pitchAt(a.y),velocity:93}]);return}
    if(e.pointerType==='touch'&&!draw&&!e.target.closest('[data-n]'))return
    e.preventDefault()
    area.focus({preventScroll:true})
    media.pause()
    const el=e.target.closest('[data-n]'),multi=e.shiftKey||e.metaKey||e.ctrlKey
    if(!el&&draw){add(a);return}
    const box=document.createElement('div')
    box.className='edRect'
    if(el){
      const id=+el.dataset.n
      if(!seq.selected.has(id)||multi)pick(id,multi)
      if(!seq.selected.has(id))return
    }else area.append(box)
    drag={a,el,box,multi,resize:e.target.classList.contains('edEdge'),dt:0,dm:0,start:new Set(seq.selected)}
    area.setPointerCapture(e.pointerId)
  }
  area.onpointermove=e=>{
    if(!drag)return
    const {a,el,box,multi,start,resize}=drag,b=pos(e)
    if(Math.abs(a.x-b.x)+Math.abs(a.y-b.y)<3&&!drag.moved)return
    drag.moved=true
    if(el){
      drag.dt=snap((b.x-a.x)/layout.unit*480)
      drag.dm=resize?0:Math.round((a.y-b.y)/layout.row)
      for(const g of area.querySelectorAll('.picked')){
        const dx=drag.dt*layout.unit/480
        if(!resize)g.setAttribute('transform',`translate(${dx} ${-drag.dm*layout.row})`)
        else {
          const w=layout.boxes.find(n=>n.id===+g.dataset.n).w
          g.querySelector('rect').setAttribute('width',Math.max(4,w+dx))
        }
      }
      $('edHint').textContent=(resize?'Length ':'Move ')+(drag.dt>0?'+':'')+beats(drag.dt)+' beats'+(resize?'':' · '+drag.dm+' semitones')
    }else{
      const l=Math.min(a.x,b.x),r=Math.max(a.x,b.x),t=Math.min(a.y,b.y),bottom=Math.max(a.y,b.y)
      Object.assign(box.style,{left:l+'px',top:t+'px',width:(r-l)+'px',height:(bottom-t)+'px'})
      seq.selected=new Set(multi?start:[])
      for(const n of layout.boxes)if(n.x<r&&n.x+n.w>l&&n.y<bottom&&n.y+n.h>t)seq.selected.add(n.id)
      selection()
    }
  }
  area.onpointerup=e=>{
    if(!drag)return
    const {box,el,dt,dm,resize,moved,a}=drag
    drag=null
    box.remove()
    if(area.hasPointerCapture(e.pointerId))area.releasePointerCapture(e.pointerId)
    tools(draw)
    if(el){
      if(dt||dm)alter(n=>resize?{...n,ticks:n.ticks+dt}:{...n,tick:n.tick+dt,midi:n.midi+dm})
      else if(moved)render()
    }else if(!moved){seq.selected.clear();setCursor(gridAt(a.x));selection()}
  }
  area.onpointercancel=()=>{if(drag){drag=null;render()}}
  function keyboard(e){
    e.stopPropagation()
    if(dialog.open||e.target.matches('input,select,textarea')||busy)return
    const cmd=e.metaKey||e.ctrlKey
    const action=cmd?{
      KeyZ:()=>$(e.shiftKey?'edRedo':'edUndo').click(),KeyY:()=>$('edRedo').click(),
      KeyC:copy,KeyV:()=>$('edPaste').click(),KeyS:()=>$('edSave').click(),
      KeyA:()=>{seq.selected=new Set(seq.part.notes.map(n=>n.id));selection()}
    }[e.code]:{
      Space:toggle,Delete:()=>$('edDelete').click(),Backspace:()=>$('edDelete').click(),
      ArrowUp:()=>transpose(e.shiftKey?12:1),ArrowDown:()=>transpose(e.shiftKey?-12:1),
      ArrowLeft:()=>seq.selected.size?move(-step()):setCursor(cursor-step()),
      ArrowRight:()=>seq.selected.size?move(step()):setCursor(cursor+step()),
      KeyN:record.workbench?()=>$('edFlag')?.click():null,
      KeyK:record.workbench?()=>{if(!e.repeat)$('edChecked')?.click()}:null,
      KeyL:record.workbench?()=>{if(!e.repeat)$('edPhrase')?.click()}:null,
      KeyV:()=>tools(false),KeyP:()=>tools(true),KeyQ:()=>$('edQuantize').click(),
      Escape:()=>{seq.selected.clear();tools(false);selection()}
    }[e.code]
    if(action){e.preventDefault();action()}
  }
  document.addEventListener('keydown',keyboard,true)
  const observer=new ResizeObserver(()=>{if(!disposed&&!drag)render()})
  observer.observe(box)
  setCursor(cursor)
  media.onloadedmetadata=()=>{
    if(disposed)return
    media.currentTime=seq.clock.time(cursor)
    media.playbackRate=Number($('edSpeed').value)
    if(resumeOnLoad){resumeOnLoad=false;toggle()}
  }
  media.onerror=()=>{
    resumeOnLoad=false
    if(!disposed&&record.workbench)notify('音频无法载入，请切换原录音或确认吉他轨文件是否完整。')
  }
  if(restored){status('Draft restored');notify(tr('Restored your local draft'))}
  if(record.workbench){
    on('Help',()=>modal('独奏校谱帮助',
      '<p>选中音符后，可在右侧试换同音弦品、修改时值，或标记推弦、滑音和揉弦。双击下方空格可添加音符。</p>'+
      '<p>「选音循环」会带上前后约 0.3 秒。切换原录音、所选吉他轨和谱面试听，可以对比同一位置。黄色虚线只表示建议复听。若听到双音，可点「补回候选高音」，初始时值跟随选中的音符。选中音符可点「音高曲线」，对照录音估计和谱面标注。</p>'+
      '<p>N 下一处 · L 选音循环 · K 标记已核对或重标待听。核对进度只存在当前浏览器和版本中。取消选中后可重置。循环播放中按 N 会接着循环下一处。</p>'+
      '<p>空格 播放或暂停<br>V / P 选择或绘制<br>↑ ↓ 移半音，按住 Shift 移八度<br>← → 按网格移动<br>Q 量化 · Delete 删除<br>Ctrl + Z 撤销 · Ctrl + S 保存版本</p>'+
      '<p>左上角箭头回到谱面和视频。「分轨台」保存草稿并跳回录音的对应时间。请先「保存版本」，再导出已修改的谱。</p>'))
  }
  $('edPlay').focus({preventScroll:true})
}
