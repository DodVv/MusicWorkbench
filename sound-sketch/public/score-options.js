// The import panel applies to new files; the editor panel applies to the selected stem.
const labels = new Map([
  ['Standard','标准 EADGBE'], ['Half step down','降半音 E♭'], ['Whole step down','降全音 D'],
]);
const field = id => document.getElementById(id);
const key = (prefix, name) => prefix + '-' + name;

export function setupOptions(caps) {
  for (const prefix of ['auto','score']) {
    const host=field(key(prefix,'options'));
    host.hidden=!caps?.autoScore;
    if (host.hidden || host.children.length) continue;
    host.innerHTML='<summary>扒谱参数 · 可选</summary><div class="score-controls"></div>'+
      '<p class="caption">把位留空时自动识别。远离琴头的独奏可填常用把位，品数从变调夹起算。</p>';
    const add=(name,title,element)=>{
      const label=document.createElement('label');
      element.id=key(prefix,name);
      label.append(title,element);
      host.querySelector('div').append(label);
    };
    function number(name,title,min,max,value='') {
      const input=document.createElement('input');
      Object.assign(input,{type:'number',min,max,step:1,placeholder:'自动',value});
      if(value!=='') input.required=true;
      add(name,title,input);
    }
    if (caps.soloLead) {
      const lead=document.createElement('select');
      lead.add(new Option('常规 · 可含双音','normal'));
      lead.add(new Option('电吉他单音 Solo · V7','lead'));
      lead.value='lead';
      add('lead','识别模式',lead);
      const hint=document.createElement('p');
      hint.className='caption lead-note';
      hint.textContent='单音模式会筛选一条主旋律，核对八度与泛音，在起音挤到同一格时尝试按三十二分音符区分。双音、和弦和多把吉他建议选常规模式。';
      host.append(hint);
      lead.onchange=()=>{
        hint.hidden=lead.value!=='lead';
        host.querySelector('summary').textContent=hint.hidden?'扒谱参数 · 可选':'扒谱参数 · 电吉他单音 Solo';
      };
      lead.onchange();
    }
    const tuning=document.createElement('select');
    for (const value of caps.tunings) tuning.add(new Option(labels.get(value)||value,value));
    add('tuning','调弦',tuning);
    if(prefix==='auto') number('bpm','速度 BPM',35,240);
    number('meter','每小节拍数 /4',2,12,4);
    number('capo','变调夹（品）',0,12,0);
    number('hand','常用把位（品）',1,24);
    field(key(prefix,'capo')).oninput=()=>{
      field(key(prefix,'hand')).max=24-Number(field(key(prefix,'capo')).value||0);
    };
  }
}

export function readOptions(prefix) {
  const host=field(key(prefix,'options'));
  const values={};
  for (const name of ['bpm','tuning','meter','capo','hand','lead']) {
    const input=field(key(prefix,name));
    if (!input || (host.hidden && host.contains(input))) continue;
    if(!input.checkValidity()) {
      if (host.contains(input)) host.open=true;
      input.reportValidity();
      return null;
    }
    if(name==='lead')values.lead=input.value==='lead';
    else values[name]=name==='tuning'?input.value:input.value===''?null:Number(input.value);
  }
  return values;
}

export function showOptions(task) {
  for (const [name,value] of Object.entries({bpm:'',tuning:'Standard',meter:4,capo:0,hand:''})) {
    const input=field(key('score',name));
    if(input)input.value=task?.[name]??value;
  }
  field('score-capo')?.oninput();
  const lead=field('score-lead');
  if(lead){lead.value=task?.lead?'lead':'normal';lead.onchange();}
}
