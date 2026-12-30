import {api,convertNcm,upload} from './api.js?v=8';
import {setupOptions,readOptions} from './score-options.js?v=8';
import {scorePanel} from './score.js?v=8';
import {Mixer,peaks,makeSample,toWav} from './audio.js';

const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const icon=id=>`<svg aria-hidden="true"><use href="#i-${id}"/></svg>`;
const escape=s=>String(s??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const time=s=>`${Math.floor(Math.max(0,s)/60)}:${String(Math.floor(Math.max(0,s)%60)).padStart(2,'0')}`;
const mixer=new Mixer();
// randomUUID requires a secure context; LAN HTTP on phones may lack it.
const uid=()=>globalThis.crypto?.randomUUID?.()||`local-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
const state={online:false,caps:null,jobs:[],pending:[],conversions:[],current:null,sample:false,loading:null,audioLoading:null,uploading:false,polling:false,exporting:false,loadGeneration:0};
const panel=scorePanel(state,mixer,toast,openJob,()=>{redrawWaves();syncTransport();});
const ACTIVE=new Set(['queued','preparing','loading','separating','cancelling']);
const colors=[['#ede0d3','#c8b19b','#bf9c80','♩'],['#e4ddf2','#b3a2cf','#a493c3','♬'],['#e1e8d1','#b3c291','#9bac79','〰'],['#f2e4ca','#c7b188','#c3a16c','♫'],['#dde7e5','#a8bfbb','#8baaa5','✧'],['#e9e2d6','#c6bba5','#b2a086','L'],['#e9e2d6','#c6bba5','#b2a086','#b2a086']];
let toastTimer,animationFrame;
function toast(message){$('#toast').textContent=message;$('#toast').classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').classList.remove('show'),5000);}
function action(fn){return async(...args)=>{try{await fn(...args);}catch(e){if(e.name!=='AbortError')toast(e.message||'操作未完成，请重试');}};}
function stored(key,fallback){try{return JSON.parse(localStorage.getItem(key))??fallback;}catch{return fallback;}}
function save(key,value){try{localStorage.setItem(key,JSON.stringify(value));}catch{throw new Error('浏览器存储不可用，无法保存本地预设');}}
function download(blob,name){const link=document.createElement('a');link.href=URL.createObjectURL(blob);link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(link.href),15000);}
function connection(online){
  state.online=online;
  const score=online && state.caps?.scorePort && state.scoreOnline!==false;
  $('#connection-dot').classList.toggle('online',Boolean(score));
  $('#connection-text').textContent=score?'分轨与扒谱已连接':online?'分轨在线 · 扒谱离线':'本机服务离线';
  $('#device-badge').textContent=online?state.caps?.device||'已连接':'引擎未连接';
  $('#service-alert').hidden=Boolean(score);
  $('#auto-tab').title=score?'':'请先连接本机扒谱服务';
  $('#service-alert span').textContent=online?'扒谱服务未连接，分轨仍可用。请重启桌面工作台。':'本机服务已断开。请保存后重新打开桌面工作台。';
  for(const a of [$('#guitar-library'),$('#score-library')]){
    a.hidden=!score;
    if(score)a.href='http://127.0.0.1:'+state.caps.scorePort+'/?library=1';
  }
}
let normalModel='htdemucs_6s', guitarModel='direct';
function view(name){
  if(!['studio','guitar','projects','presets','settings'].includes(name))name='studio';
  const guitar=name==='guitar';
  const wasGuitar=state.view==='guitar';
  if(wasGuitar)guitarModel=$('#model-select').value;
  else if(state.view==='studio')normalModel=$('#model-select').value;
  state.view=name;
  $$('.page-view').forEach(e=>e.hidden=e.id!=='view-'+(guitar?'studio':name));
  $$('[data-view]').forEach(e=>{const active=e.dataset.view===name;e.classList.toggle('active',active);active?e.setAttribute('aria-current','page'):e.removeAttribute('aria-current');});
  $('#page-title').textContent={studio:'分轨工作台',guitar:'吉他扒谱',projects:'我的作品',presets:'混音预设',settings:'偏好设置'}[name];
  $('#view-studio').classList.toggle('guitar-page',guitar);
  $('.hero').hidden=guitar;
  $('#score-title .step').textContent=guitar?'02':'03';
  $('#mixer-title .step').textContent=guitar?'03':'02';
  $('.sticky-note .note-title').firstChild.textContent=guitar?'校谱快捷键 ':'灵感便利贴 ';
  $('.sticky-note p').innerHTML=guitar?'N · 下一处疑点<br>L · 选音循环<br>K · 标记已核对':'只留下鼓和贝斯，<br>试着给熟悉的旋律<br>换一种心情。';
  $('.sticky-note .handwritten').textContent=guitar?'Ctrl + S  保存版本':'try something new!';
  $('.guitar-intro').hidden=$('#guitar-modes').hidden=!guitar;
  if((guitar||name==='studio')&&!state.pending.length&&!state.uploading){
    $('#model-select').value=guitar?guitarModel:normalModel;
  }
  if(guitar&& !['direct','htdemucs_6s'].includes($('#model-select').value)){
    if(state.pending.length)toast('保留队列中的模型。请先选择直通或带伴奏模式再扒谱。');
    else $('#model-select').value='direct';
  }
  if(state.caps)updateModel();
  document.title=guitar?'吉他扒谱 · MusicWorkbench':'MusicWorkbench · 分轨与吉他谱';
  history.replaceState(null,'',`#${name}`);
  if(name==='projects')renderProjects();
  if(name==='presets')renderPresets();
  window.scrollTo({top:0,behavior:'auto'});
}
$$('[data-source]').forEach(b=>b.onclick=()=>{
  $('#model-select').value=b.dataset.source;
  guitarModel=b.dataset.source;
  updateModel();
});
$('#reconnect').onclick=()=>poll();
$$('[data-view]').forEach(e=>e.onclick=()=>view(e.dataset.view));$$('[data-go]').forEach(e=>e.onclick=()=>view(e.dataset.go));$('.brand').onclick=e=>{e.preventDefault();view('studio');};window.addEventListener('hashchange',()=>view(location.hash.slice(1)));

function modal(title,html){$('#modal-title').textContent=title;$('#modal-body').innerHTML=html;if(!$('#modal').open)$('#modal').showModal();}
$('#close-modal').onclick=()=>$('#modal').close();
$('#modal').addEventListener('click',e=>{if(e.target===$('#modal')){const r=e.target.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)e.target.close();}});
$('#help-button').onclick=()=>modal('一点小提示，一点新灵感',`<div class="dialog-help"><p><strong>01 · 放进音频</strong><br>选择或拖入多首歌，完整录音请选精细分轨，点击“分轨并扒谱”。已有吉他轨选直通，点击“直接扒谱”。</p><p><strong>02 · 试试不同的听法</strong><br>S 只听选中的轨道，M 让某一轨安静。单击波形可跳转，拖动波形可选择循环片段。底部“原曲 / 混音”可随时对照。</p><p><strong>03 · 只扒一段 Solo</strong><br>在波形上拖选，或填写 A–B 秒数。选「电吉他单音 Solo」后点「只扒选区」。双音和和弦请保留常规模式。「直接编辑」可循环听一个音、查看音高曲线并另存版本。</p><p><strong>04 · 保存和导出</strong><br>保存项目可恢复音量和循环设置。导出混音和分轨请下载 ZIP。乐谱请在校谱页保存版本后导出。</p><p>空格：播放 / 暂停。手机上也可以触摸拖动波形。任务取消会等待 Python 引擎的安全检查点，不会强杀线程。</p></div>`);

function addFiles(files){
  let added=0;
  for(const file of files){if(!/\.(mp4|m4v|mov|mkv|webm|mp3|wav|flac|m4a|aac|ogg)$/i.test(file.name)){toast(`不支持的格式：${file.name}`);continue;}if(!file.size||file.size>512*1024*1024){toast(`文件需小于 512 MB：${file.name}`);continue;}if(/\.ncm$/i.test(file.name)){startNcmConversion(file);continue;}if(state.pending.some(p=>p.file===file))continue;state.pending.push({id:uid(),file,status:'waiting',progress:0,model:$('#model-select').value});added++;}
  renderQueue();if(added)toast(`已添加 ${added} 首音频，点击下方按钮继续`);
}

async function startNcmConversion(file){
  if(!state.online){toast('Python 引擎尚未连接，无法转换 NCM');return;}
  if(state.conversions.some(item=>item.file.name===file.name&&item.file.size===file.size&&item.status!=='failed'))return;
  const item={id:uid(),kind:'ncm',file,status:'uploading',progress:0,controller:new AbortController()};state.conversions.push(item);renderQueue();
  try{
    const converted=await convertNcm(file,progress=>{item.progress=progress;renderQueue();},item.controller.signal);
    Object.assign(item,{status:'completed',url:converted.url,filename:converted.filename,metadata:converted.metadata});
    triggerDownload(item.url,item.filename);toast(`「${file.name}」已转换为 MP3`);
  }catch(error){if(error.name==='AbortError')state.conversions=state.conversions.filter(conversion=>conversion!==item);else{item.status='failed';item.error=error.message;toast(error.message);}}
  renderQueue();
}

function triggerDownload(url,filename){const link=document.createElement('a');link.href=url;link.download=filename;document.body.append(link);link.click();link.remove();}
$('#choose-files').onclick=()=>$('#file-input').click();$('#file-input').onchange=e=>{addFiles([...e.target.files]);e.target.value='';};
const dropzone=$('#dropzone');let dragDepth=0;
dropzone.addEventListener('dragenter',e=>{e.preventDefault();dragDepth++;dropzone.classList.add('dragging');});dropzone.addEventListener('dragover',e=>e.preventDefault());dropzone.addEventListener('dragleave',()=>{if(--dragDepth<=0)dropzone.classList.remove('dragging');});dropzone.addEventListener('drop',e=>{e.preventDefault();dragDepth=0;dropzone.classList.remove('dragging');addFiles([...e.dataTransfer.files]);});
const healthLabel={missing:'缺少文件',invalid:'校验失败',unreadable:'无法读取',ready:'已校验'};
function modelIssue(id) {
  const caps=state.caps;
  const files=caps?.modelHealth?.[id];
  if(files) {
    return Object.entries(files).filter(([,v])=>v!=='ready').map(([key,v])=>key+' '+healthLabel[v]).join('、');
  }
  const names=caps?.missingWeights?.[id]||[];
  return names.length?'缺少 '+names.join('、'):'';
}

function updateModel(){
  const caps=state.caps;
  setupOptions(caps);
  const model=$('#model-select').value;
  const issue=modelIssue(model);
  for(const b of $$('[data-source]')){
    b.disabled=state.uploading;
    b.setAttribute('aria-pressed',String(b.dataset.source===model));
  }
  const direct=model==='direct';
  const five=model==='htdemucs_6s';
  const ready=state.online && !issue;
  const button=$('#auto-tab');
  const pitch=caps?.modelHealth?.score?.['nmp.onnx'];
  const disabled=Boolean(pitch&&pitch!=='ready');
  const status=$('#weight-state');
  $('#start-jobs').textContent=direct?'仅载入':'仅分轨';
  $('#start-jobs').disabled=state.uploading||!ready;
  button.disabled=state.uploading||!ready||!caps?.scorePort||state.scoreOnline===false||disabled||!(direct||five);
  button.firstChild.textContent=direct?'直接扒谱 ':'分轨并扒谱 ';
  $('#model-select').disabled=state.uploading;
  status.textContent=!state.online?'引擎未连接':issue?'模型不可用':direct?'直通 · 无需分轨':
    (five?'Demucs 五轨':'Demucs 四轨')+' · 就绪';
  status.classList.toggle('missing',!ready);
  $('#model-note').textContent=!state.online?'正在尝试重新连接本机引擎。':
    issue?issue+'。请检查偏好设置中的模型目录，或改选可用模型。':
    disabled?'Basic Pitch '+healthLabel[pitch]+'。可先试听或分轨，请检查 Fretveil/models/nmp.onnx。':
    direct?'已有吉他轨或独奏视频可直接扒谱。含伴奏的录音建议使用精细分轨。':
    five?(caps?.autoScore?'上传完成后由本机自动提取吉他并生成六线谱。可关闭网页，请保持工作台运行。':'请保留本页，分轨后将自动识别吉他。')
    :'四轨模型把吉他归入其他轨。提取独立吉他请选择精细分轨。';
  $('#model-details').hidden=!caps?.modelHealth;
  $('#server-note').hidden=!state.online||!caps?.scorePort||!!caps?.autoScore;
  $('#auto-options').hidden=!caps?.autoScore||!(five||direct);
  for(const option of $('#model-select').options){
    const label=option.dataset.label ||= option.textContent;
    const issue=modelIssue(option.value);
    option.textContent=label+(issue?(/失败|无法/.test(issue)?' · 异常':' · 未安装'):'');
  }
  for(const item of state.pending)if(['waiting','failed'].includes(item.status))item.model=model;
  panel.render();
  renderQueue();
}

$('#model-details').onclick=()=>{
  const caps=state.caps;
  const titles={htdemucs_6s:'精细分轨 · 五轨',htdemucs:'速度优先 · 四轨',htdemucs_ft:'细节优先 · 四轨',score:'扒谱模型和试听音色'};
  const blocks=Object.entries(caps.modelHealth).map(([id,files])=>{
    const items=Object.entries(files).map(([file,health])=>'<li><code>'+escape(file)+'</code> · '+escape(healthLabel[health])+'</li>').join('');
    return '<h3>'+escape(titles[id])+'</h3><ul>'+items+'</ul>';
  });
  modal('本地模型状态','<div class="weight-report">'+blocks.join('')+
    '<p>五轨、Basic Pitch 和音色库核对完整 SHA-256。四轨模型使用文件名中的校验前缀，扒谱无需安装四轨模型。</p>'+
    '<p>分轨目录为 <code>'+escape(caps.settings.model_cache_dir||'Engine\\runtime\\torch\\hub')+'\\checkpoints</code>。音符识别与试听音色位于 <code>Engine\\Fretveil\\models</code>。</p></div>');
};
$('#model-select').onchange=updateModel;
$('#refresh-models').onclick=action(async()=>{
  try {
    state.caps=await api.capabilities();
    connection(true);
  } catch(error) {
    connection(false);
    throw error;
  } finally { updateModel(); }
});

async function startJobs(automatic){
  if(state.uploading)return;
  if(!state.pending.some(p=>p.status==='waiting'||p.status==='failed')){
    toast('请先选择文件或拖到导入区');
    $('#choose-files').focus();
    return;
  }
  if(!state.online)throw new Error('Python 引擎尚未连接，请重新打开工作台后再试');
  const options=automatic && state.caps?.autoScore ? readOptions('auto') : null;
  if (automatic && state.caps?.autoScore && !options) return;
  state.uploading=true;
  updateModel();
  try{
    for(const item of [...state.pending]){
      if(!state.pending.includes(item)||!['waiting','failed'].includes(item.status))continue;
      item.status='uploading';
      item.controller=new AbortController();
      renderQueue();
      try{
        const job=await upload(item.file,item.model,p=>{item.progress=p;renderQueue();},item.controller.signal,options);
        state.jobs=state.jobs.filter(j=>j.id!==job.id);
        state.jobs.push(job);
        state.pending=state.pending.filter(p=>p!==item);
        state.focusJob=job.id;
        if(automatic)panel.enqueue(job,'guitar',options||{});
      }catch(error){
        if(error.name==='AbortError')state.pending=state.pending.filter(p=>p!==item);
        else{item.status='failed';item.error=error.message;toast(error.message);}
      }
      renderQueue();
    }
  }finally{
    state.uploading=false;
    updateModel();
    await poll();
  }
}
$('#start-jobs').onclick=action(()=>startJobs(false));
$('#auto-tab').onclick=action(()=>startJobs(true));

function queueHTML(item,local=false){
  if(local&&item.kind==='ncm'){
    const status=item.status==='uploading'?`正在上传并解密为 MP3 · ${Math.round(item.progress*100)}%`:item.status==='failed'?item.error:'已转换为 MP3';
    const button=item.status==='completed'?`<button class="text-button" data-download-ncm="${escape(item.id)}">下载 MP3 ↓</button>`:item.status==='failed'?`<button class="text-button" data-retry-ncm="${escape(item.id)}">重新转换 ↻</button>`:`<button class="text-button" data-remove-ncm="${escape(item.id)}">取消</button>`;
    return `<article class="queue-item"><strong title="${escape(item.file.name)}">${escape(item.file.name)}</strong><div class="queue-status">${escape(status)}</div>${item.status==='uploading'?'<div class="busy-line"></div>':''}<footer><small>${(item.file.size/1048576).toFixed(1)} MB · NCM</small>${button}</footer></article>`;
  }
  const status=local?(item.status==='uploading'?`上传中 ${Math.round(item.progress*100)}%`:item.status==='failed'?item.error:'等待开始 · '+({'direct':'已有吉他轨 · 直通','htdemucs_6s':'精细分轨 · 五轨','htdemucs':'速度优先 · 四轨','htdemucs_ft':'细节优先 · 四轨'}[item.model])):panel.summary(item)||item.message;
  const active=!local&&ACTIVE.has(item.status);
  let button=local?`<button class="text-button" data-remove="${item.id}">移除 ×</button>`:active?`<button class="text-button" data-cancel="${item.id}" ${item.status==='cancelling'?'disabled':''}>取消</button>`:item.status==='completed'?`<button class="text-button" data-open="${item.id}">试听与扒谱 ↗</button>`:`<button class="text-button" data-retry="${item.id}">重新尝试 ↻</button>`;
  return `<article class="queue-item"><strong title="${escape(local?item.file.name:item.name)}">${escape(local?item.file.name:item.name)}</strong><div class="queue-status">${escape(status)}</div>${active?'<div class="busy-line"></div>':''}<footer><small>${local?(item.file.size/1048576).toFixed(1)+' MB':item.status==='completed'?(item.cached?'缓存命中 · ':'')+time(item.duration):'Python 引擎'}</small>${button}</footer></article>`;
}
function renderQueue(){
  $('#file-summary').hidden=!state.pending.length;
  $('#file-summary').textContent=state.pending.length===1?'已选择 · '+state.pending[0].file.name:('已选择 '+state.pending.length+' 个文件');
  const recent=[...state.jobs].sort((a,b)=>b.created-a.created).slice(0,30);
  const conversions=state.conversions||[];
  $('#queue-count').textContent=state.pending.length+panel.count()+state.jobs.filter(j=>ACTIVE.has(j.status)).length+conversions.filter(c=>c.status==='uploading').length;
  $('#queue-list').innerHTML=conversions.map(c=>queueHTML(c,true)).join('')+state.pending.map(p=>queueHTML(p,true)).join('')+recent.map(j=>queueHTML(j)).join('')||`<div class="queue-empty">${icon('note')}<p>这里还很安静</p><small>一次可以放进多首歌</small></div>`;
  $$('[data-remove]').forEach(b=>b.onclick=()=>{const item=state.pending.find(p=>p.id===b.dataset.remove);item?.controller?.abort();state.pending=state.pending.filter(p=>p.id!==b.dataset.remove);renderQueue();});
  $$('[data-cancel]').forEach(b=>b.onclick=action(async()=>{b.disabled=true;await api.cancel(b.dataset.cancel);await poll();}));
  $$('[data-retry]').forEach(b=>b.onclick=action(async()=>{const job=await api.retry(b.dataset.retry);state.focusJob=job.id;panel.retry(job);await poll();}));
  $$('[data-open]').forEach(b=>b.onclick=action(()=>openJob(b.dataset.open)));
  $$('[data-remove-ncm]').forEach(b=>b.onclick=()=>{const item=state.conversions.find(c=>c.id===b.dataset.removeNcm);item?.controller?.abort();state.conversions=state.conversions.filter(c=>c.id!==b.dataset.removeNcm);renderQueue();});
  $$('[data-download-ncm]').forEach(b=>b.onclick=()=>{const item=state.conversions.find(c=>c.id===b.dataset.downloadNcm);if(item)triggerDownload(item.url,item.filename);});
  $$('[data-retry-ncm]').forEach(b=>b.onclick=()=>{const item=state.conversions.find(c=>c.id===b.dataset.retryNcm);if(item){state.conversions=state.conversions.filter(c=>c!==item);startNcmConversion(item.file);}});
}
$('#clear-queue').onclick=action(async()=>{state.pending=state.pending.filter(p=>p.status==='uploading');for(const j of state.jobs.filter(j=>j.status==='queued'))await api.cancel(j.id);renderQueue();await poll();toast('已清空等待任务，当前处理继续');});

async function poll(){
  if(state.polling)return;
  state.polling=true;
  try{
    const jobs=await api.jobs();
    const selected=state.jobs.find(job=>job.id===state.current);
    if(selected&&!jobs.some(job=>job.id===selected.id))jobs.push(selected);
    state.jobs=jobs;
    const reconnect=!state.online;
    if(reconnect)state.caps=await api.capabilities();
    const previous=state.scoreOnline;
    state.scoreOnline=Boolean(state.caps?.scorePort)&&await api.scoreHealth().then(r=>r.ready).catch(()=>false);
    connection(true);
    if(reconnect||previous!==state.scoreOnline)updateModel();
    panel.sync();
    renderQueue();
    renderProjects();
  }catch{
    connection(false);
    updateModel();
    return;
  }finally{
    state.polling=false;
  }
  const focus=state.jobs.find(item=>item.id===state.focusJob);
  if(focus && !ACTIVE.has(focus.status)){
    state.focusJob=null;
    if(focus.status==='completed'&&!mixer.playing){
      try{await openJob(focus.id);}catch(error){toast(error.message);}
    }else if(focus.status==='failed')toast(focus.message);
  }
  if(state.scoreOnline!==false)panel.refresh();
}

function title(name,meta,sample=false){$('#song-title').textContent=name;$('#song-meta').textContent=meta;$('#transport-title').textContent=name;$('#transport-subtitle').textContent=sample?'内置合成小样 · 非分离结果':'多轨同步试听 · 混音';$('#sample-label').hidden=!sample;$('#play').disabled=false;$('#mixer-status').textContent=`${mixer.tracks.length} 条音轨已就绪`;$('#mixer-status').classList.remove('loading-note');}
async function openJob(id){
  let job=state.jobs.find(j=>j.id===id);
  if(!job&&/^[0-9a-f]{32}$/.test(id)){
    job=await api.job(id);
    state.jobs.push(job);
  }
  if(!job||job.status!=='completed')throw new Error(job?.message||'任务尚未完成');
  state.focusJob=null;
  const generation=++state.loadGeneration;state.loading=null;mixer.pause();$('#play').disabled=true;view(state.view==='guitar'?'guitar':'studio');
  try{
    // Peaks live outside the job list payload, so fetch them once per opened work.
    let wavePeaks={};
    try{wavePeaks=await api.peaks(id)||{};}catch{wavePeaks={};}
    if(generation!==state.loadGeneration)return;
    const tracks=job.stems.map(stem=>({...stem,buffer:null,duration:stem.duration||job.duration,peaks:wavePeaks[stem.name]||null,volume:stem.experimental?0:1,mute:false,solo:false}));
    mixer.load(tracks);state.current=id;state.sample=false;panel.sync();panel.render();if(job.mix)await mixer.restore(job.mix);
    if(generation!==state.loadGeneration)return;
    title(job.name,`${time(mixer.duration)} · ${(job.sampleRate/1000).toFixed(1)} kHz · ${job.cached?'来自缓存':'分离完成'}`);renderTracks();syncTransport();$('#mixer-status').textContent='波形已就绪，播放时载入音频';
  }catch(e){if(generation===state.loadGeneration){$('#mixer-status').textContent='打开失败，请重新尝试';$('#play').disabled=!mixer.duration;}throw e;}
}

async function ensureCurrentAudio(original=mixer.mode==='original'){
  if(state.sample||!state.current)return true;
  const identifier=state.current, generation=state.loadGeneration;
  const current=()=>generation===state.loadGeneration&&identifier===state.current;
  while(state.audioLoading){
    await state.audioLoading;
    if(!current())return false;
  }
  const gains=mixer.gains();
  const needed=original?[]:mixer.tracks.filter((track,index)=>!track.buffer&&gains[index]>0);
  if(!needed.length&&(!original||mixer.original))return true;
  const job=state.jobs.find(item=>item.id===identifier);
  const load=async(url,label)=>{
    const response=await fetch(url);
    if(!response.ok)throw new Error('无法读取'+label);
    try{return await mixer.decode(await response.blob());}
    catch{throw new Error('浏览器无法解码'+label);}
  };
  $('#play').disabled=true;
  $('#mixer-status').textContent=original?'正在载入原曲…':'正在载入所选音轨…';
  $('#mixer-status').classList.add('loading-note');
  const pending=(async()=>{
    if(original){
      const buffer=await load(job.original,'原曲');
      if(!current())return false;
      mixer.original=buffer;
    }else{
      for(const track of needed){
        const buffer=await load(track.url,track.label);
        if(!current())return false;
        track.buffer=buffer;
      }
    }
    $('#mixer-status').textContent=original?'原曲已就绪':'所选音轨已就绪';
    redrawWaves();
    return true;
  })();
  state.audioLoading=pending;
  try{return await pending;}
  catch(error){
    if(current())$('#mixer-status').textContent='载入失败，请重试';
    throw error;
  }finally{
    if(state.audioLoading===pending)state.audioLoading=null;
    if(current()){
      $('#mixer-status').classList.remove('loading-note');
      $('#play').disabled=!mixer.duration;
    }
  }
}

async function refreshMix(){
  mixer.update();
  if(!mixer.playing||mixer.mode!=='mix')return;
  const gains=mixer.gains();
  if(!mixer.tracks.some((track,index)=>gains[index]&&!track.buffer))return;
  mixer.pause();
  if(await ensureCurrentAudio(false))await mixer.play();
  syncTransport();
}

async function sample(){
  ++state.loadGeneration;state.loading=null;$('#sample-button').disabled=true;
  try{const data=makeSample(mixer.context());mixer.load(data.tracks,data.original);state.current=null;state.sample=true;panel.render();title('午后散步 · 一段合成小样',`0:20 · 五轨 · 仅用于体验试听与混音`,true);renderTracks();syncTransport();}
  finally{$('#sample-button').disabled=false;}
}
$('#sample-button').onclick=action(sample);$('#empty-sample').onclick=action(sample);

function drawWave(canvas,track){
  const rect=canvas.getBoundingClientRect();if(!rect.width)return;const dpr=devicePixelRatio||1;canvas.width=rect.width*dpr;canvas.height=rect.height*dpr;const ctx=canvas.getContext('2d');ctx.scale(dpr,dpr);const values=track.peaks||(track.buffer?(track.peaks=peaks(track.buffer)):[]);ctx.strokeStyle=canvas.dataset.color;ctx.lineWidth=1.5;ctx.lineCap='round';const count=Math.min(values.length,Math.floor(rect.width/3));ctx.beginPath();for(let i=0;i<count;i++){const a=Math.max(1,values[Math.floor(i/count*values.length)]*rect.height*.43);const x=i/count*rect.width+1;ctx.moveTo(x,rect.height/2-a);ctx.lineTo(x,rect.height/2+a);}ctx.stroke();
  if(mixer.loop){ctx.fillStyle='#a295c32b';ctx.fillRect(mixer.loop.start/mixer.duration*rect.width,0,(mixer.loop.end-mixer.loop.start)/mixer.duration*rect.width,rect.height);}
}
function renderTracks(){
  $('#tracks').innerHTML=mixer.tracks.map((t,i)=>{const [bg,border,color,symbol]=colors[i%colors.length];return `<div class="track-row${t.mute?' muted':''}" style="--track-bg:${bg};--track-border:${border};animation-delay:${i*.035}s" data-track="${i}"><div class="track-name"><span class="track-icon">${i===6?'R':symbol}</span><span>${escape(t.label)}${t.experimental?'<small>实验性</small>':''}</span></div><canvas class="track-wave" tabindex="0" role="slider" aria-label="${escape(t.label)}波形，左右键跳转" aria-valuemin="0" aria-valuemax="${Math.round(mixer.duration)}" aria-valuenow="0" data-wave="${i}" data-color="${color}"></canvas><div class="track-actions"><button data-solo="${i}" aria-label="独奏${escape(t.label)}" aria-pressed="${t.solo}">S</button><button data-mute="${i}" aria-label="静音${escape(t.label)}" aria-pressed="${t.mute}">M</button></div><label class="track-volume"><input type="range" min="0" max="100" value="${Math.round(t.volume*100)}" data-volume="${i}" aria-label="${escape(t.label)}音量"><output>${Math.round(t.volume*100)}%</output></label></div>`;}).join('');
  $$('[data-solo]').forEach(button=>button.onclick=action(async()=>{
    const track=mixer.tracks[+button.dataset.solo];
    track.solo=!track.solo;
    if(track.solo&&track.volume===0){
      track.volume=1;
      track.temporaryVolume=true;
    }else if(!track.solo&&track.temporaryVolume){
      track.volume=0;
      delete track.temporaryVolume;
    }
    const input=button.closest('.track-row').querySelector('[data-volume]');
    input.value=Math.round(track.volume*100);
    input.nextElementSibling.textContent=input.value+'%';
    button.setAttribute('aria-pressed',track.solo);
    await refreshMix();
  }));
  $$('[data-mute]').forEach(button=>button.onclick=action(async()=>{
    const track=mixer.tracks[+button.dataset.mute];
    track.mute=!track.mute;
    button.setAttribute('aria-pressed',track.mute);
    button.closest('.track-row').classList.toggle('muted',track.mute);
    await refreshMix();
  }));
  $$('[data-volume]').forEach(input=>input.oninput=action(async()=>{
    const track=mixer.tracks[+input.dataset.volume];
    delete track.temporaryVolume;
    track.volume=+input.value/100;
    input.nextElementSibling.textContent=input.value+'%';
    await refreshMix();
  }));
  $$('[data-wave]').forEach(canvas=>{
    const t=mixer.tracks[+canvas.dataset.wave];drawWave(canvas,t);let start=null;
    const ratio=e=>Math.max(0,Math.min(1,(e.clientX-canvas.getBoundingClientRect().left)/canvas.getBoundingClientRect().width));
    canvas.onpointerdown=e=>{start=ratio(e);canvas.setPointerCapture(e.pointerId);};
    canvas.onpointerup=action(async e=>{if(start===null)return;const end=ratio(e);if(Math.abs(end-start)<.025)await mixer.seek(end*mixer.duration);else await mixer.setLoop({start:Math.min(start,end)*mixer.duration,end:Math.max(start,end)*mixer.duration});start=null;syncTransport();redrawWaves();});
    canvas.onpointercancel=()=>{start=null;};canvas.onkeydown=action(async e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();await mixer.seek(mixer.position+(e.key==='ArrowRight'?2:-2));canvas.setAttribute('aria-valuenow',Math.round(mixer.position));}});
  });
}
function redrawWaves(){$$('[data-wave]').forEach(c=>drawWave(c,mixer.tracks[+c.dataset.wave]));}
new ResizeObserver(()=>redrawWaves()).observe($('#tracks'));
$('#reset-mix').onclick=action(async()=>{await mixer.restore({});await refreshMix();renderTracks();syncTransport();toast('已恢复默认混音');});
async function togglePlay(){if(!mixer.duration)return toast('先打开一首作品，或试试试听小样');if(mixer.playing)mixer.pause();else if(await ensureCurrentAudio())await mixer.play();syncTransport();}
$('#play').onclick=action(togglePlay);$('#rewind').onclick=action(async()=>{await mixer.seek(mixer.loop?.start||0);syncTransport();});
$('#seek').oninput=action(async e=>{await mixer.seek(+e.target.value/1000*mixer.duration);syncTransport();});
$('#master-volume').oninput=e=>mixer.setVolume(+e.target.value/100);
$('#mode-original').onclick=action(async()=>{if(await ensureCurrentAudio(true))await mixer.setMode('original');syncTransport();});$('#mode-mix').onclick=action(async()=>{if(await ensureCurrentAudio(false))await mixer.setMode('mix');syncTransport();});
$('#loop-toggle').onclick=action(async()=>{if(!mixer.duration)return toast('先打开音频再设置循环');await mixer.setLoop(mixer.loop?null:{start:0,end:mixer.duration});redrawWaves();syncTransport();});
$('#loop-range-button').onclick=()=>{
  if(!mixer.duration)return toast('先打开音频再设置循环');
  modal('这一段，值得再听一遍',`<p class="dialog-copy">设置起点与终点，或在任一轨道的波形上拖动选区。</p><form id="loop-form"><label class="dialog-field">起点（秒）<input type="number" name="start" min="0" max="${mixer.duration}" step="any" value="${(mixer.loop?.start||0).toFixed(3)}" required></label><label class="dialog-field">终点（秒）<input type="number" name="end" min="0.1" max="${mixer.duration}" step="any" value="${Math.floor((mixer.loop?.end||mixer.duration)*1000)/1000}" required></label><p class="range-hint">当前总时长 ${time(mixer.duration)}。循环片段至少 0.1 秒。</p><div class="dialog-actions"><button type="button" class="button outline" id="clear-loop">清除循环</button><button class="button purple">开始循环 ${icon('loop')}</button></div></form>`);
  $('#loop-form').onsubmit=action(async e=>{e.preventDefault();const data=new FormData(e.target),start=+data.get('start'),end=+data.get('end');if(!Number.isFinite(start)||!Number.isFinite(end)||start<0||end>mixer.duration+.001||end-start<.1)throw new Error('请设置有效的循环范围');await mixer.setLoop({start,end});redrawWaves();syncTransport();$('#modal').close();});
  $('#clear-loop').onclick=action(async()=>{await mixer.setLoop(null);redrawWaves();syncTransport();$('#modal').close();});
};
function syncTransport(){
  panel.range();
  $('#play').innerHTML=icon(mixer.playing?'pause':'play');$('#play').setAttribute('aria-label',mixer.playing?'暂停':'播放');$('#loop-toggle').setAttribute('aria-pressed',Boolean(mixer.loop));$('#mode-original').classList.toggle('selected',mixer.mode==='original');$('#mode-original').setAttribute('aria-pressed',mixer.mode==='original');$('#mode-original').disabled=!(mixer.original||state.current);$('#mode-mix').classList.toggle('selected',mixer.mode==='mix');$('#mode-mix').setAttribute('aria-pressed',mixer.mode==='mix');$('#duration').textContent=time(mixer.duration);$('#loop-range-button').textContent=mixer.loop?`${time(mixer.loop.start)}–${time(mixer.loop.end)}`:'A–B 选区';
}
function frame(){const p=mixer.position;$('#current-time').textContent=time(p);if(document.activeElement!==$('#seek'))$('#seek').value=mixer.duration?p/mixer.duration*1000:0;if($('#play').getAttribute('aria-label')!==(mixer.playing?'暂停':'播放'))syncTransport();animationFrame=requestAnimationFrame(frame);}frame();
document.addEventListener('keydown',action(async e=>{if(e.code==='Space'&&!e.repeat&&!$('#modal').open&&!['INPUT','TEXTAREA','SELECT','BUTTON'].includes(e.target.tagName)){e.preventDefault();await togglePlay();}}));
window.addEventListener('pagehide',()=>{mixer.pause();cancelAnimationFrame(animationFrame);});window.addEventListener('pageshow',()=>{cancelAnimationFrame(animationFrame);frame();});

function renderProjects(){
  const jobs=state.jobs.filter(j=>j.status==='completed').sort((a,b)=>b.created-a.created);$('#project-count').textContent=jobs.length;
  $('#projects-grid').innerHTML=jobs.map(j=>`<article class="paper collection-card"><div class="card-icon">♫</div><h3 title="${escape(j.name)}">${escape(j.name)}</h3><p>${time(j.duration||0)} · ${escape(String(j.stems.length))} 条音轨 · ${escape(new Date((j.created||0)*1000).toLocaleDateString('zh-CN'))}<br>${j.mix?'已保存混音项目':'原始分轨'}${j.cached?' · 缓存命中':''}</p><div class="card-actions"><button class="button outline" data-project-open="${escape(j.id)}">继续创作 ${icon('arrow')}</button><span class="caption">${escape(j.model)}</span></div></article>`).join('')||'<div class="empty-collection">还没有作品，先放一首歌进来吧。<br>分离完成后，作品会自动保存在这里。</div>';
  $$('[data-project-open]').forEach(b=>b.onclick=action(()=>openJob(b.dataset.projectOpen)));
}
$('#refresh-projects').onclick=action(async()=>{await poll();if(!state.online)throw new Error('服务未连接，暂时无法刷新作品');toast('作品已更新');});
$('#save-project').onclick=action(async()=>{if(!state.current)throw new Error('请打开已分离的作品后保存项目；小样可保存为混音预设');await api.saveProject(state.current,mixer.state());await poll();toast('项目已保存，下次打开会恢复混音与循环');});

function presets(){const result=stored('sound-sketch-presets',[]);return Array.isArray(result)?result:[];}
function renderPresets(){
  const list=presets();$('#presets-grid').innerHTML=list.map(p=>`<article class="paper collection-card"><div class="card-icon">✳</div><h3>${escape(p.name)}</h3><p>${Object.keys(p.mix.weights||{}).length} 条音轨的混音配方<br>${new Date(p.created).toLocaleDateString('zh-CN')} · 保存在此浏览器</p><div class="card-actions"><button class="button outline" data-preset="${escape(p.id)}">应用到当前混音 ↗</button><button class="text-button" data-delete-preset="${escape(p.id)}">删除</button></div></article>`).join('')||'<div class="empty-collection">还没有收藏的声音配方。<br>调整工作台里的音量和独奏，再点击“存为预设”。</div>';
  $$('[data-preset]').forEach(b=>b.onclick=action(async()=>{if(!mixer.duration)throw new Error('先打开一首作品或试听小样');await mixer.restore(list.find(p=>p.id===b.dataset.preset).mix);await refreshMix();renderTracks();syncTransport();view('studio');toast('配方已应用，听听现在的感觉');}));
  $$('[data-delete-preset]').forEach(b=>b.onclick=action(()=>{save('sound-sketch-presets',list.filter(p=>p.id!==b.dataset.deletePreset));renderPresets();toast('预设已删除');}));
}
function savePreset(){
  if(!mixer.duration)return toast('先打开一首作品或试听小样');
  modal('给这份声音配方起个名字',`<p class="dialog-copy">保存音量、静音、独奏与循环选区。预设保存在当前浏览器。</p><form id="preset-form"><label class="dialog-field">预设名称<input name="name" maxlength="60" placeholder="例如：只想听见节奏" required autocomplete="off"></label><div class="dialog-actions"><button class="button purple">收藏配方 ${icon('check')}</button></div></form>`);
  $('#preset-form').onsubmit=action(e=>{e.preventDefault();const name=new FormData(e.target).get('name').trim();if(!name)throw new Error('写一个名字再保存吧');save('sound-sketch-presets',[...presets(),{id:uid(),name,mix:mixer.state(),created:Date.now()}]);$('#modal').close();renderPresets();toast('配方已收藏');});
}
$('#save-preset').onclick=savePreset;$('#new-preset').onclick=savePreset;

$('#export-button').onclick=()=>{
  if(!mixer.duration)return toast('先打开一首作品或试听小样');
  if(state.exporting)return toast('正在导出，完成后会提示下载');
  if(state.sample){modal('带走这段小样',`<p class="dialog-copy">试听小样由浏览器合成，可按当前音量、静音与独奏设置导出 WAV。真实作品支持 WAV、FLAC 与 MP3 分轨打包导出。</p><button id="download-sample" class="button purple">下载当前混音 WAV ${icon('download')}</button>`);$('#download-sample').onclick=action(()=>{download(toWav(mixer),'午后散步-试听混音.wav');$('#modal').close();toast('已生成 WAV 小样');});return;}
  const formats=state.caps?.formats||['wav','flac'];
  const sourceRate=state.jobs.find(j=>j.id===state.current)?.sampleRate||mixer.tracks[0].sampleRate||44100;
  modal('把喜欢的声音带走',`<p class="dialog-copy">分轨按原始音量导出；“当前混音”使用你的音量、静音和独奏设置。导出完整音频，循环选区只用于试听。</p><form id="export-form"><div class="export-checks">${mixer.tracks.map(t=>`<label><input type="checkbox" name="stem" value="${escape(t.name)}" ${t.experimental?'':'checked'}>${escape(t.label)}</label>`).join('')}</div><label class="dialog-field">格式<select name="format">${formats.map(f=>`<option value="${f}">${f.toUpperCase()}${f==='mp3'?' · 压缩音频':' · 无损'}</option>`).join('')}</select></label><div class="export-checks"><label><input type="checkbox" name="mixdown" checked>包含当前混音</label></div><p class="caption" style="margin-top:18px">${(sourceRate/1000).toFixed(1)} kHz · WAV / FLAC 使用 24-bit · 打包为 ZIP 下载</p><div class="dialog-actions"><button class="button purple">开始导出 ${icon('download')}</button></div></form>`);
  $('#export-form').onsubmit=action(async e=>{
    e.preventDefault();const data=new FormData(e.target),stems=data.getAll('stem');if(!stems.length&&!data.has('mixdown'))throw new Error('至少选择一条音轨或当前混音');
    const button=e.target.querySelector('button');button.disabled=true;
    try{const task=await api.export(state.current,{stems,format:data.get('format'),mixdown:data.has('mixdown'),mix:mixer.state()});state.exporting=true;$('#modal').close();toast('正在后台导出，可以继续试听');watchExport(task.id);}finally{button.disabled=false;}
  });
};
async function watchExport(id){
  try{const result=await api.exportStatus(id);if(result.status==='failed')throw new Error(result.message);if(result.status==='completed'){state.exporting=false;modal('声音已经装进信封',`<p class="dialog-copy">分轨和混音已打包完成。点击下载，继续你的下一段创作。</p><a class="button purple" href="${escape(result.url)}" download="sound-sketch-stems.zip">下载分轨 ZIP ${icon('download')}</a>`);}else setTimeout(()=>watchExport(id),1000);}
  catch(e){state.exporting=false;toast(e.message);}
}

$('#settings-form').onsubmit=action(async e=>{
  e.preventDefault();const form=new FormData(e.target);const settings=await api.settings({device:form.get('device'),model:form.get('model'),model_cache_dir:form.get('model_cache_dir')});state.caps=await api.capabilities();$('#model-select').value=settings.model;updateModel();save('sound-sketch-reduce-motion',$('#reduce-motion').checked);toast('偏好设置已保存，下次分离时生效');
});
$('#reduce-motion').checked=stored('sound-sketch-reduce-motion',false);document.body.classList.toggle('reduced-motion',$('#reduce-motion').checked);$('#reduce-motion').onchange=action(e=>{document.body.classList.toggle('reduced-motion',e.target.checked);save('sound-sketch-reduce-motion',e.target.checked);});
$('#diagnostics-button').onclick=action(async()=>{const diagnostics=await api.diagnostics();download(new Blob([JSON.stringify({...diagnostics,browser:navigator.userAgent,webAudio:Boolean(window.AudioContext),exportStatus:state.exporting},null,2)],{type:'application/json'}),'sound-sketch-diagnostics.json');toast('诊断信息已下载，详细日志保存在服务数据目录');});
$('#clear-data-button').onclick=action(async()=>{if(!confirm('这会删除本机任务、分轨缓存、导出，确定继续吗？'))return;const result=await api.clearData();++state.loadGeneration;mixer.pause();mixer.load([]);state.jobs=[];state.conversions=[];state.pending=[];state.current=null;state.sample=false;panel.clear();state.loading=null;$('#play').disabled=true;renderQueue();renderProjects();syncTransport();toast(`已清理数据，释放 ${(result.freedBytes/1073741824).toFixed(2)} GB`);});
$('#sink-select').onchange=action(async e=>{if(!mixer.context().setSinkId)throw new Error('此浏览器不支持指定输出设备，请在系统设置中切换');try{await mixer.ctx.setSinkId(e.target.value);}catch{e.target.value='';throw new Error('无法切换输出设备，请检查系统音频设置');}});
async function devices(){try{if(!navigator.mediaDevices?.enumerateDevices)return;const list=await navigator.mediaDevices.enumerateDevices();for(const d of list.filter(d=>d.kind==='audiooutput'&&d.deviceId))$('#sink-select').add(new Option(d.label||'音频输出设备',d.deviceId));if('setSinkId' in AudioContext.prototype)$('#sink-help').textContent='可用设备受浏览器权限限制，也可在系统设置中切换';else $('#sink-select').disabled=true;}catch{}}

async function init(){
  view(location.hash.slice(1));renderProjects();renderPresets();syncTransport();devices();
  try{state.caps=await api.capabilities();connection(true);const preferred=state.caps.settings.model;
    normalModel=modelIssue(preferred)
      ? (modelIssue('htdemucs_6s')?'direct':'htdemucs_6s') : preferred;
    if(!state.pending.length)$('#model-select').value=state.view==='guitar'?guitarModel:normalModel;
    updateModel();
    for(const [name,value]of Object.entries(state.caps.settings)){const control=$(`#settings-form [name="${name}"]`);if(control)control.value=value;}$('#settings-form option[value="cuda"]').disabled=!state.caps.cuda;await poll();}

  catch(e){connection(false);updateModel();$('#settings-note').textContent='当前仅可体验本地试听；请重启工作台后再使用分离与导出。';}
  panel.resume();
  panel.sync();
  const params=new URLSearchParams(location.search);
  if(params.has('job')){
    try {
      await openJob(params.get('job'));
      await panel.restoreLink(params);
      if(mixer.loop)await mixer.setLoop(null);
      await mixer.seek(Number(params.get('time'))||0);
      syncTransport();
    } catch(error){toast(error.message);}
    history.replaceState(null,'',location.pathname+'#studio');
  }
  // The demo remains explicit and is opened only when requested.
  setInterval(()=>{if(!document.hidden||state.focusJob||panel.pending()||state.jobs.some(j=>ACTIVE.has(j.status)))poll();},1800);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll();});
}
init();
