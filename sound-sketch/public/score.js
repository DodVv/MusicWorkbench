import {request} from './api.js?v=8';
import {readOptions,showOptions} from './score-options.js?v=8';

const byId = id => document.getElementById(id);
const run = byId('score-run');
const cancel = byId('score-cancel');
const open = byId('score-open');
const edit = byId('score-edit');
const status = byId('score-message');
const track = byId('score-track');
const bpm = byId('score-bpm');
const clip = byId('score-clip');
const restore = byId('score-restore-range');
const prior = byId('score-previous');
const progress = byId('score-progress');
const banner = byId('auto-status');
const locate = byId('auto-locate');
const storageKey = 'workbench-scores-v2';
const validId = value => /^[a-f0-9]{32}$/.test(value);
const tracks = ['guitar', 'guitar_left', 'guitar_right', 'original'];
const labels = {guitar:'吉他', original:'原录音 · 直通', guitar_left:'声像 L · 实验性', guitar_right:'声像 R · 实验性'};
const keyOf = (job, part) => job + '/' + part;
const inProgress = task => ['waiting','sending','working','cancelling'].includes(task?.phase);

function stage(message) {
  if (!message) return '正在扒谱';
  if (/[一-龥]/.test(message)) return message;
  const stages=[
    [/Waiting/i,'等待扒谱引擎'],[/recording|performance/i,'对齐录音与预览画面'],
    [/hand|fretboard|position/i,'分析手部把位'],[/decoding/i,'读取所选音轨'],
    [/notes and chords/i,'识别音高与起音'],[/note attacks/i,'定位起音'],
    [/rhythm/i,'分析节奏'],[/strings and frets/i,'分配弦和品位'],
    [/sustained/i,'核对时值与演奏技巧'],[/chord changes/i,'分析和声'],
    [/guitar pro|tab ready/i,'生成 Guitar Pro 乐谱'],
  ];
  return stages.find(([match])=>match.test(message))?.[1]||'正在扒谱';
}

function explain(message) {
  if (/no notes fit/i.test(message))return '没有音符符合当前指法范围，请核对调弦和变调夹。';
  if (/no readable audio|could not be read|ends unexpectedly/i.test(message))return '无法读取完整音轨，请检查源文件或缩短选区。';
  if (/missing basic pitch/i.test(message))return '缺少 Basic Pitch 模型，请检查 Fretveil/models/nmp.onnx。';
  if (/no clear guitar|audio is silent/i.test(message)) {
    return '吉他轨较弱，未识别到可用音符。先独奏试听，可改选其他轨道或用原录音直通。';
  }
  if (/20 minutes|one second/i.test(message)) return '请选择时长 1 秒至 20 分钟的片段。';
  if (/disk space|processing stopped/i.test(message)) return '扒谱中断，请检查磁盘空间和音频格式。已保留分轨结果。';
  return message || '扒谱失败，可使用已有分轨重试。';
}

export function scorePanel(state, mixer, toast, openJob, redraw) {
  const tasks = new Map();
  let selectedJob = null;
  let last = null;
  let refreshing = false;
  let restored = false;
  const selection = () => tasks.get(keyOf(state.current, track.value));

  function save(task) {
    if (task) tasks.set(keyOf(task.job,task.track), task);
    try {
      sessionStorage.setItem(storageKey,JSON.stringify([...tasks.values()]));
    } catch {}
  }

  function message(task) {
    switch (task?.phase) {
      case 'waiting': return '等待吉他轨就绪';
      case 'sending': return '正在提交吉他轨';
      case 'working': return (task.stage||'正在扒谱') + ' · ' + Math.round(100*(task.progress||0)) + '%';
      case 'cancelling': return '正在取消扒谱';
      case 'done': return '六线谱已生成'+(task.lead?' · 单音 Solo':'')+(task.end!=null?' · 原录音 '+task.start.toFixed(2)+'–'+task.end.toFixed(2)+' 秒':'');
      case 'failed': return task.error;
      case 'cancelled': return '已取消扒谱，可以重新开始。';
      default: return '';
    }
  }

  // A job can have independent scores for the stem and for a manually selected source.
  // Reopen the most recent score, but never change an active track during polling.
  function latest(job) {
    const candidates=tracks.map(name=>tasks.get(keyOf(job.id,name))).filter(Boolean);
    const ranked=candidates.sort((a,b)=>(b.stamp||0)-(a.stamp||0));
    return ranked.find(t=>inProgress(t)||t.phase==='done'||validId(t.previous))||ranked[0];
  }

  function previousRange(task) {
    if(!Number.isFinite(task?.start)||!Number.isFinite(task.end)||task.start<0||
       task.end>mixer.duration+.001||task.end-task.start<1-1e-7||task.end-task.start>1200+1e-7)return null;
    return {start:task.start,end:Math.min(mixer.duration,task.end)};
  }

  function range() {
    const row=byId('score-range');
    row.hidden=!state.caps?.scoreClip || !state.current || !track.value;
    if (row.hidden) return;
    const loop=mixer.loop;
    const current=selection();
    const previous=previousRange(current);
    restore.hidden=!previous||Boolean(loop&&Math.abs(loop.start-previous.start)<.00001&&Math.abs(loop.end-previous.end)<.00001);
    if(!restore.hidden)restore.title=previous.start.toFixed(2)+'–'+previous.end.toFixed(2)+' 秒，只恢复循环，不提交任务';
    run.textContent=loop||current?.end!=null?'扒整段录音':current?.phase==='done'?'重新扒谱':current?.phase==='failed'?'重试扒谱':'生成六线谱';
    const valid=loop && loop.end-loop.start>=1-1e-7 && loop.end-loop.start<=1200+1e-7;
    clip.hidden=!loop;
    clip.disabled=run.disabled || !valid;
    clip.textContent=valid?'只扒选区 · '+(loop.end-loop.start).toFixed(2)+' 秒':'只扒选区';
    byId('score-range-label').textContent=!loop?'也可在波形上拖选 Solo 段落。':
      loop.start.toFixed(2)+'–'+loop.end.toFixed(2)+' 秒'+(valid?' · 复用当前音轨':' · 选区需为 1 秒至 20 分钟');
  }

  function render() {
    const job = state.jobs.find(item => item.id === state.current);
    if (selectedJob !== state.current) {
      selectedJob = state.current;
      track.replaceChildren();
      for (const name of tracks) {
        if (job?.stems.some(stem => stem.name === name) ||
            (name==='original' && state.caps?.originalScore && job?.model==='htdemucs_6s' && track.options.length)) {
          track.add(new Option(labels[name],name));
        }
      }
      const recent=job && latest(job);
      if(recent&&[...track.options].some(o=>o.value===recent.track)) track.value=recent.track;
      showOptions(selection());
    }
    const task = selection();
    const busy = inProgress(task);
    byId('score-title').closest('.score-card').classList.toggle('no-recording',!job);
    const pitch=state.caps?.modelHealth?.score?.['nmp.onnx'];
    const available = Boolean(state.online && state.scoreOnline!==false && job?.status==='completed' && track.value && state.caps?.scorePort);
    track.disabled = !available;
    bpm.disabled = busy;
    for(const field of byId('score-options').querySelectorAll('input,select')) field.disabled=busy;
    run.disabled = busy || !available || Boolean(pitch&&pitch!=='ready');
    run.textContent = task?.phase==='done'?'重新扒谱':task?.phase==='failed'?'重试扒谱':'生成六线谱';
    range();
    cancel.hidden = !busy || !task.id;
    cancel.disabled = task?.phase==='cancelling';
    progress.hidden = !busy;
    progress.value = task?.progress || 0;
    edit.hidden = open.hidden = task?.phase!=='done'&&!task?.previous;
    edit.disabled=open.disabled=prior.disabled=!state.online||state.scoreOnline===false;
    prior.hidden=!state.caps?.scoreVersions||task?.phase!=='done'||!validId(task.previous)||task.previous===task.id;
    open.textContent=task?.phase==='done'?'打开谱面 ↗':'打开上一版 ↗';
    edit.textContent=task?.phase==='done'?'直接编辑 ↗':'编辑上一版 ↗';
    status.textContent = message(task) || (pitch&&pitch!=='ready'?'Basic Pitch 不可用，请检查模型详情。':!job ? (state.view==='guitar'?'请先在上方选择文件，点击「直接扒谱」或「分轨并扒谱」。完成后可在这里打开六线谱、校谱和导出。':'打开作品后可选择吉他轨，支持对照原视频校谱。') :
      !track.value ? '此作品没有独立吉他轨。请选择五轨模型或导入已有吉他轨。' :
      track.value==='original' ? '直接分析原录音，包含伴奏。适合吉他较突出的片段，不重新分轨。' :
      track.value==='guitar' ? '默认使用完整吉他轨。速度留空时自动估计。' :
      '实验性声像拆分可能混入其他乐器，建议先独奏试听。');
    if(task?.phase==='done' && task.title)status.textContent+=' · '+task.title;
    const weak=task?.phase==='done' && Number.isFinite(task.inputPeakDb) && task.inputPeakDb < -42;
    if(weak)status.textContent+=' · 输入峰值 '+task.inputPeakDb+' dBFS，信号偏弱。'+
      (job?.model==='htdemucs_6s'&&track.value!=='original'?'可切换「原录音 · 直通」对照。':'请先核对录音的有效音量。');
    status.classList.toggle('weak',weak);
    const recent = [...tasks.values()].reverse();
    const featured = recent.find(item=>inProgress(item)&&item.id) || recent.find(inProgress) || tasks.get(last);
    banner.hidden = !featured;
    if (featured) {
      banner.classList.toggle('failed',featured.phase==='failed');
      const job = state.jobs.find(item=>item.id===featured.job);
      const phase = featured.phase==='waiting' ? job?.message || '等待分轨' : message(featured);
      byId('auto-message').textContent = featured.name + ' · ' + phase;
      locate.textContent = featured.phase==='done'?'查看六线谱 ↓':'查看任务 ↓';
      locate.onclick = async () => {
        try {
          if (job?.status!=='completed') {
            byId('queue-list').scrollIntoView({block:'center'});
            return;
          }
          if (state.current!==job.id) await openJob(job.id);
          track.value=featured.track;
          showOptions(featured);
          render();
          byId('score-title').scrollIntoView({block:'center'});
        } catch(error) { toast(error.message); }
      };
    }
  }

  function sync() {
    if (!restored || !state.caps?.autoScore) return;
    let changed=false;
    for (const job of state.jobs) {
      for (const record of Object.values(job.scores||{})) {
        if (!tracks.includes(record.track)) continue;
        const key=keyOf(job.id,record.track);
        const old=tasks.get(key);
        // Keep a returned edit or more recent local action while a list request is in flight.
        if (old?.submitting || (old?.stamp && old.stamp>record.stamp)) continue;
        const stopped=['failed','cancelled','interrupted'].includes(job.status);
        const phase=record.phase==='waiting' && stopped?'failed':record.phase;
        if (old && old.stamp===record.stamp && (old.phase===phase ||
            (old.id===record.id && ['done','cancelled','failed','cancelling'].includes(old.phase) && phase==='working'))) continue;
        if (old?.id && !old.stamp && (old.id===record.id || old.baseId===record.id) && old.phase==='done') {
          old.stamp=record.stamp;
          continue;
        }
        const task={...record,job:job.id,name:job.name,server:true,phase,
          error:stopped?job.message:record.error?explain(record.error):'',progress:phase==='done'?1:0};
        tasks.set(key,task);
        if (!last || (tasks.get(last)?.stamp||0) < record.stamp) last=key;
        if (key===keyOf(state.current,track.value) && !old) showOptions(task);
        changed=true;
      }
    }
    if(changed)save();
    if(changed||[...tasks.values()].some(t=>t.phase==='waiting'))render();
  }

  function enqueue(job, part='guitar', options={}) {
    const key=keyOf(job.id,part);
    const prior=tasks.get(key);
    if (inProgress(prior)) return;
    last=key;
    const queued=job.status!=='completed'?job.scores?.[part]:null;
    save({job:job.id,name:job.name,track:part,...options,phase:'waiting',progress:0,
      previous:prior?.phase==='done'?prior.id:prior?.previous,server:!!queued,
      submitting:!queued,...queued});
    render();
  }

  async function advance(task) {
    if (!inProgress(task)) return;
    if (task.phase==='sending') return;
    if (task.phase==='waiting') {
      const job=state.jobs.find(item=>item.id===task.job);
      if (!job) return;
      if (['failed','cancelled','interrupted'].includes(job.status)) {
        task.phase='failed';
        task.error=job.message || '分轨未完成，请在处理队列中重试。';
        return;
      }
      if (job.status!=='completed'||task.server) return;
      if (task.track!=='original' && !job.stems.some(stem=>stem.name===task.track)) {
        task.phase='failed';
        task.error='没有可用吉他轨，需选择五轨模型。';
        return;
      }
      task.phase='sending';
      save(task);
      render();
      const result=await request('/api/jobs/'+task.job+'/score',{
        method:'POST',body:{track:task.track,bpm:task.bpm,tuning:task.tuning,capo:task.capo,hand:task.hand,meter:task.meter,start:task.start,end:task.end,lead:task.lead}
      });
      if(tasks.get(keyOf(task.job,task.track))!==task)return;
      task.submitting=false;
      task.id=result.id;
      task.phase='working';
      save(task);
      return;
    }
    const result=await request('/api/scores/'+task.id);
    task.progress=result.progress||0;
    task.stage=stage(result.message);
    if(result.state==='cancelling') task.phase='cancelling';
    if (result.state==='done') {
      task.phase='done';
      task.inputPeakDb=result.inputPeakDb;
      toast(task.name+' · 六线谱已生成');
    } else if (result.state==='cancelled') {
      task.phase='cancelled';
    } else if (result.state==='error') {
      task.phase='failed';
      task.error=explain(result.message);
    }
  }

  let reschedule=false;
  let rotation=0;
  async function checkTask(current) {
    try {
      await advance(current);
      current.errors=0;
    } catch (error) {
      current.errors=(current.errors||0)+1;
      if (current.phase==='sending'||current.errors>=3) {
        current.submitting=false;
        current.phase='failed';
        current.error=explain(error.message)+' 可从谱库查看已提交的任务。';
      }
    }
  }

  async function refresh() {
    if(!state.online)return;
    if(refreshing){reschedule=true;return;}
    refreshing=true;
    try {
      const list=[...tasks.values()];
      const active=list.filter(task=>inProgress(task)&&task.id).sort((a,b)=>(a.stamp||0)-(b.stamp||0));
      const waiting=list.filter(task=>!task.server&&task.phase==='waiting');
      const next=waiting.find(task=>state.jobs.some(j=>j.id===task.job&&j.status==='completed'))||waiting[0];
      // Hand off manual requests right away. The back end serializes the actual work.
      // Check the selected score, the oldest job, and one rotating item in large batches.
      const checks=new Set();
      if(next)checks.add(next);
      if(active.length){
        checks.add(active[0]);
        if(active.includes(selection()))checks.add(selection());
        checks.add(active[rotation++%active.length]);
      }
      if(!checks.size)return;
      await Promise.all([...checks].map(checkTask));
      save();
      render();
    } finally {
      refreshing=false;
      if(reschedule){reschedule=false;queueMicrotask(refresh);}
    }
  }

  track.onchange=()=>{
    if(selection())showOptions(selection());
    render();
  };
  byId('score-range-set').onclick=()=>byId('loop-range-button').click();
  restore.onclick=async()=>{
    const previous=previousRange(selection());
    if(!previous)return;
    try { await mixer.setLoop(previous); redraw(); }
    catch(error) { toast(error.message); }
  };
  clip.onclick=()=>transcribe(true);
  run.onclick=()=>transcribe(false);
  function transcribe(onlyClip) {
    const job=state.jobs.find(item=>item.id===state.current);
    const options=readOptions('score');
    if (!job || !options || !track.value || run.disabled) return;
    if(onlyClip) {
      if(!mixer.loop || clip.disabled) return;
      Object.assign(options,{start:mixer.loop.start,end:mixer.loop.end});
    }
    enqueue(job,track.value,options);
    refresh();
  };
  cancel.onclick=async()=>{
    const task=selection();
    if (!inProgress(task) || !task.id) return;
    task.phase='cancelling';
    render();
    try { await request('/api/scores/'+task.id,{method:'DELETE'}); }
    catch (error) {
      if(task.phase==='cancelling')task.phase='working';
      toast(error.message);
    }
    render();
  };

  function navigate(editor) {
    const task=selection();
    const target=task?.phase==='done'?task.id:task?.previous;
    if (!validId(target)) return;
    mixer.pause();
    const url=new URL('http://127.0.0.1:'+state.caps.scorePort);
    url.searchParams.set('project',target);
    url.searchParams.set('sourceTime',mixer.position);
    if (editor) url.searchParams.set('edit','1');
    location.assign(url);
  }
  async function useVersion(job,part,id) {
    const record=await request('/api/jobs/'+job.id+'/score-link',{method:'PUT',body:{id,track:part}});
    if(!state.jobs.some(item=>item.id===job.id))return;
    last=keyOf(job.id,part);
    save({...record,job:job.id,name:job.name,progress:1,server:true});
    if(state.current===job.id && track.value===part)showOptions(selection());
    render();
  }
  prior.onclick=async()=>{
    const task=selection();
    const job=state.jobs.find(item=>item.id===state.current);
    if(!job||!validId(task?.previous)||inProgress(task))return;
    prior.disabled=true;
    try { await useVersion(job,track.value,task.previous);toast('已切换谱面版本，原版本仍保留在谱库。'); }
    catch(error) { toast(error.message); }
    finally {prior.disabled=false;}
  };
  open.onclick=()=>navigate(false);
  edit.onclick=()=>navigate(true);

  return {
    render, enqueue, refresh, sync, range,
    pending:()=>[...tasks.values()].some(inProgress),
    count:()=>[...tasks.values()].filter(t=>inProgress(t)&&t.phase!=='waiting').length,
    summary(job) {
      if(job.status!=='completed')return '';
      const task=latest(job);
      if(!task)return '';
      return (task.track==='guitar'?'':labels[task.track]+' · ')+message(task);
    },
    retry(job) {
      const task=tasks.get(keyOf(job.id,'guitar'));
      if(task?.phase==='failed' && !task.id && !job.scores) enqueue(job,'guitar',{bpm:task.bpm});
    },
    clear() { tasks.clear(); last=null; save(); render(); },
    async restoreLink(params) {
      const id=params.get('score'), part=params.get('track');
      if(!validId(id)||!tracks.includes(part)||!state.current) return;
      if (![...track.options].some(option=>option.value===part)) return;
      track.value=part;
      const job=state.jobs.find(item=>item.id===state.current);
      if(!inProgress(selection())) {
        const source=selection();
        if(state.caps?.scoreVersions) {
          try { await useVersion(job,part,id); }
          catch(error){toast(error.message);}
          return;
        }
        const start=Math.max(0,Number(params.get('offset'))||0),length=Number(params.get('length'));
        const end=length>0&&Number.isFinite(length)&&(start>0||length<job.duration-.12)?start+length:null;
        save({...source,job:job.id,name:job.name,track:part,id,start,end,phase:'done',progress:1,baseId:source?.baseId||source?.id});
      }
      showOptions(selection());
      render();
    },
    resume() {
      restored=true;
      try {
        const items=JSON.parse(sessionStorage.getItem(storageKey)||'[]');
        const legacy=JSON.parse(sessionStorage.getItem('workbench-score')||'null');
        if(!items.length&&legacy)items.push({...legacy,track:'guitar',phase:legacy.ready?'done':'working'});
        for (const task of items) {
          if(!validId(task.job)||!tracks.includes(task.track)||!state.jobs.some(job=>job.id===task.job))continue;
          if(task.phase==='sending'&&!task.server){
            task.submitting=false;
            task.phase='failed';
            task.error='提交时页面被刷新，请先在谱库确认是否已完成。';
          }
          if(task.phase!=='waiting' && task.id && !validId(task.id)) continue;
          last=keyOf(task.job,task.track);
          tasks.set(last,task);
        }
        sessionStorage.removeItem('workbench-score');
      } catch {}
      render();
      sync();
      refresh();
    }
  };
}
