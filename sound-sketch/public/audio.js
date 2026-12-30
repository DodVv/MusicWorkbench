/** All stems share one AudioContext clock, including loop and A/B changes. */
export class Mixer {
  constructor(){this.ctx=null;this.tracks=[];this.original=null;this.nodes=[];this.offset=0;this.started=0;this.playing=false;this.mode='mix';this.loop=null;this.volume=.75;this.generation=0;}
  context(){
    if(!this.ctx){this.ctx=new AudioContext();this.master=this.ctx.createGain();this.master.gain.value=this.volume;this.master.connect(this.ctx.destination);}
    return this.ctx;
  }
  async decode(blob){return this.context().decodeAudioData(await blob.arrayBuffer());}
  load(tracks,original=null){this.pause();this.tracks=tracks;this.original=original;this.offset=0;this.mode='mix';this.loop=null;}
  get duration(){return Math.max(0,...this.tracks.map(t=>t.buffer?.duration||t.duration||0));}
  get position(){
    let p=this.offset+(this.playing?Math.max(0,this.ctx.currentTime-this.started):0);
    if(this.loop&&p>=this.loop.end)p=this.loop.start+(p-this.loop.start)%(this.loop.end-this.loop.start);
    return Math.min(this.duration,p);
  }
  gains(){const solo=this.tracks.some(t=>t.solo);return this.tracks.map(t=>t.mute||solo&&!t.solo?0:t.volume);}
  async play(){
    if(!this.duration)return;
    const ctx=this.context();await ctx.resume();if(this.playing)return;
    if(this.offset>=this.duration)this.offset=0;
    if(this.loop&&(this.offset<this.loop.start||this.offset>=this.loop.end))this.offset=this.loop.start;
    // Tracks are decoded lazily, so a play request may arrive before the audio is
    // loaded. Starting a null buffer throws, so only schedule what is ready.
    // The index must come from the full track list, or gains would shift onto
    // the wrong stems whenever some tracks are still loading.
    const sourceTracks=this.mode==='original'&&this.original
      ?[{buffer:this.original}]
      :this.tracks.map((track,index)=>({track,index})).filter(entry=>entry.track.buffer);
    if(this.mode==='mix'&&!sourceTracks.length)return;
    this.playing=true;this.started=ctx.currentTime+.025;
    const gains=this.gains();const generation=++this.generation;
    this.nodes=sourceTracks.map((entry)=>{
      const track=entry.track||entry, gainValue=this.mode==='original'?1:gains[entry.index];
      const source=ctx.createBufferSource();source.buffer=track.buffer;
      const gain=ctx.createGain();gain.gain.value=gainValue;source.connect(gain);gain.connect(this.master);
      if(this.loop){source.loop=true;source.loopStart=this.loop.start;source.loopEnd=Math.min(this.loop.end,track.buffer.duration);}
      source.start(this.started,Math.min(this.offset,track.buffer.duration));
      source.onended=()=>{if(generation===this.generation&&this.playing&&!this.loop&&this.position>=this.duration-.08){this.pause();this.offset=this.duration;}};
      return {source,gain,index:entry.index};
    });
  }
  pause(){if(this.playing)this.offset=this.position;this.playing=false;this.generation++;for(const n of this.nodes){try{n.source.stop();}catch{}n.source.disconnect();n.gain.disconnect();}this.nodes=[];}
  async seek(seconds){const playing=this.playing;this.pause();this.offset=Math.max(0,Math.min(seconds,this.duration));if(playing)await this.play();}
  async setMode(mode){if(mode==='original'&&!this.original)throw new Error('当前音频没有可用原曲');const playing=this.playing;this.pause();this.mode=mode;if(playing)await this.play();}
  async setLoop(range){const playing=this.playing;this.pause();this.loop=range;if(range&&(this.offset<range.start||this.offset>=range.end))this.offset=range.start;if(playing)await this.play();}
  update(){const gains=this.gains();if(this.mode==='mix'&&this.ctx)this.nodes.forEach(node=>{if(node.index===undefined)return;node.gain.gain.setTargetAtTime(gains[node.index],this.ctx.currentTime,.015);});}
  setVolume(volume){this.volume=volume;if(this.master)this.master.gain.setTargetAtTime(volume,this.ctx.currentTime,.015);}
  state(){return {weights:Object.fromEntries(this.tracks.map(t=>[t.name,t.volume])),muted:this.tracks.filter(t=>t.mute).map(t=>t.name),solo:this.tracks.filter(t=>t.solo).map(t=>t.name),loop:this.loop};}
  async restore(state){for(const t of this.tracks){delete t.temporaryVolume;const weight=Number(state.weights?.[t.name]??(t.experimental?0:1));t.volume=Number.isFinite(weight)?Math.max(0,Math.min(1,weight)):1;t.mute=(state.muted||[]).includes(t.name);t.solo=(state.solo||[]).includes(t.name);}this.update();const r=state.loop;await this.setLoop(r&&r.end<=this.duration&&r.start>=0&&r.end-r.start>=.1?r:null);}
}

export function peaks(buffer,count=180){
  const data=buffer.getChannelData(0), result=[];
  for(let i=0;i<count;i++){let peak=0;const start=Math.floor(i*data.length/count),end=Math.floor((i+1)*data.length/count);const step=Math.max(1,Math.floor((end-start)/120));for(let j=start;j<end;j+=step)peak=Math.max(peak,Math.abs(data[j]));result.push(peak);}
  const max=Math.max(.01,...result);return result.map(p=>p/max);
}

/** An explicitly labelled generated musical example; never a fake separation. */
export function makeSample(ctx){
  const sr=ctx.sampleRate,duration=20,length=Math.floor(sr*duration);
  const names=['vocals','drums','bass','guitar','other'];
  const labels=['旋律','鼓组','贝斯','吉他','氛围'];
  const tracks=names.map((name,i)=>({name,label:labels[i],buffer:ctx.createBuffer(2,length,sr),volume:1,solo:false,mute:false,experimental:false}));
  const notes=[261.63,329.63,392,329.63,293.66,349.23,440,349.23];
  let seed=193;
  for(let i=0;i<length;i++){
    const t=i/sr,beat=t*2,p=beat%1,n=Math.floor(beat)%notes.length;
    const fade=Math.min(1,t*5,(duration-t)*3);
    seed=(seed*1664525+1013904223)>>>0;const noise=seed/4294967296*2-1;
    const melody=.095*Math.sin(2*Math.PI*notes[n]*t)*Math.exp(-p*5);
    const drum=.12*Math.sin(2*Math.PI*(55*t+3*(1-Math.exp(-p*30))))*Math.exp(-p*18)+noise*.023*Math.exp(-(beat*2%1)*32);
    const bass=.105*Math.sin(2*Math.PI*(Math.floor(beat/4)%2?73.416:65.406)*t)*(1-p*.8);
    const guitar=.05*(Math.sin(2*Math.PI*notes[n]*2*t)+.3*Math.sin(2*Math.PI*notes[n]*4*t))*Math.exp(-(beat*2%1)*7);
    const pad=.025*(Math.sin(2*Math.PI*130.813*t)+Math.sin(2*Math.PI*196*t))*(.7+.3*Math.sin(t));
    [melody,drum,bass,guitar,pad].forEach((v,j)=>{tracks[j].buffer.getChannelData(0)[i]=v*fade;tracks[j].buffer.getChannelData(1)[i]=v*fade*(j===3?.75:1);});
  }
  const original=ctx.createBuffer(2,length,sr);
  for(let c=0;c<2;c++){const out=original.getChannelData(c);for(const track of tracks){const src=track.buffer.getChannelData(c);for(let i=0;i<length;i++)out[i]+=src[i];}}
  return {tracks,original};
}

/** Small local sample exports use PCM WAV; real separation exports use Python. */
export function toWav(mixer){
  const length=Math.ceil(mixer.duration*mixer.context().sampleRate),sr=mixer.ctx.sampleRate;
  const buffer=new ArrayBuffer(44+length*4),view=new DataView(buffer);
  const write=(offset,s)=>[...s].forEach((ch,i)=>view.setUint8(offset+i,ch.charCodeAt(0)));
  write(0,'RIFF');view.setUint32(4,36+length*4,true);write(8,'WAVE');write(12,'fmt ');view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,2,true);view.setUint32(24,sr,true);view.setUint32(28,sr*4,true);view.setUint16(32,4,true);view.setUint16(34,16,true);write(36,'data');view.setUint32(40,length*4,true);
  const gains=mixer.gains();const channels=mixer.tracks.map(t=>[t.buffer.getChannelData(0),t.buffer.getChannelData(Math.min(1,t.buffer.numberOfChannels-1))]);
  for(let i=0;i<length;i++)for(let c=0;c<2;c++){let v=0;for(let t=0;t<channels.length;t++)v+=(channels[t][c][i]||0)*gains[t];v=Math.max(-1,Math.min(1,v));view.setInt16(44+i*4+c*2,v*(v<0?32768:32767),true);}
  return new Blob([buffer],{type:'audio/wav'});
}
