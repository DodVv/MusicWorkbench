/** The only HTTP boundary. Routes are implemented by ../server.py. */

/** LAN mode prints a URL whose fragment carries a per-run token; keep it for later writes.
 *  The fragment is never sent to the server, so it stays out of logs and Referers. */
const token = (() => {
  try {
    const fromFragment = new URLSearchParams(location.hash.replace(/^#/, '')).get('token');
    if (fromFragment) {
      try {sessionStorage.setItem('sound-sketch-token', fromFragment);} catch {}
      return fromFragment;
    }
    return sessionStorage.getItem('sound-sketch-token') || '';
  } catch {return '';}
})();

function writeHeaders(body) {
  return {
    'X-Sound-Sketch':'1',
    ...(token ? {'X-Sound-Sketch-Token':token} : {}),
    ...(body !== undefined ? {'Content-Type':'application/json'} : {}),
  };
}

export async function request(path, {method='GET', body, signal}={}) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 20000);
  try {
    const response = await fetch(path, {method, signal:signal || controller.signal,
      headers: method==='GET' ? {} : writeHeaders(body),
      body: body === undefined ? undefined : JSON.stringify(body)});
    const data = await response.json();
    if (!response.ok) {
      let message = data.error || `请求失败 (${response.status})`;
      if (message.includes('访问令牌')) message = '访问令牌缺失或已过期：请重新打开启动窗口里打印的带令牌网址（服务重启后令牌会更换）';
      throw new Error(message);
    }
    return data;
  } catch (e) {
    if (e.name === 'AbortError') throw new Error('服务响应超时，请检查引擎是否仍在运行');
    if (e instanceof TypeError) throw new Error('无法连接 Python 服务，请重启工作台');
    throw e;
  } finally {clearTimeout(timeout);}
}

export const api = {
  scoreHealth:()=>request('/api/score-health'),
  capabilities:()=>request('/api/capabilities'),
  job:id=>request('/api/jobs/'+id),
  jobs:()=>request('/api/jobs?limit=100'),
  peaks:id=>request(`/api/jobs/${id}/peaks`),
  cancel:id=>request(`/api/jobs/${id}/cancel`, {method:'POST',body:{}}),
  retry:id=>request(`/api/jobs/${id}/retry`, {method:'POST',body:{}}),
  saveProject:(id,mix)=>request(`/api/jobs/${id}/project`,{method:'PUT',body:mix}),
  settings:settings=>request('/api/settings',{method:'PUT',body:settings}),
  export:(id,options)=>request(`/api/jobs/${id}/exports`,{method:'POST',body:options}),
  exportStatus:id=>request(`/api/exports/${id}`),
  diagnostics:()=>request('/api/diagnostics'),
  clearData:()=>request('/api/data',{method:'DELETE'}),
};

/** Raw file upload avoids buffering multipart copies of large audio files. */
export function upload(file, model, onProgress, signal, score=null) {
  return new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest();
    const abort=()=>xhr.abort();
    if(signal?.aborted) return reject(new DOMException('已取消上传','AbortError'));
    signal?.addEventListener('abort',abort,{once:true});
    const options=score?'&score='+encodeURIComponent(JSON.stringify(score)):'';
    xhr.open('POST',`/api/jobs?filename=${encodeURIComponent(file.name)}&model=${encodeURIComponent(model)}${options}`);
    xhr.setRequestHeader('Content-Type','application/octet-stream');
    xhr.setRequestHeader('X-Sound-Sketch','1');
    if(token)xhr.setRequestHeader('X-Sound-Sketch-Token',token);
    xhr.timeout=10*60*1000;
    xhr.upload.onprogress=e=>{if(e.lengthComputable)onProgress(e.loaded/e.total);};
    xhr.onload=()=>{
      try {const data=JSON.parse(xhr.responseText);if(xhr.status>=200&&xhr.status<300)resolve(data);else reject(new Error(data.error||'上传失败'));}
      catch(e){reject(new Error('服务返回了无法识别的响应'));}
    };
    xhr.onerror=()=>reject(new Error('上传中断，请检查连接后重试'));
    xhr.ontimeout=()=>reject(new Error('上传超时，请重试'));
    xhr.onabort=()=>reject(new DOMException('已取消上传','AbortError'));
    xhr.onloadend=()=>signal?.removeEventListener('abort',abort);
    xhr.send(file);
  });
}

/** Upload and decode an NCM file directly to an MP3 download, without Demucs. */
export function convertNcm(file, onProgress, signal) {
  return new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest();
    const abort=()=>xhr.abort();
    if(signal?.aborted) return reject(new DOMException('已取消上传','AbortError'));
    signal?.addEventListener('abort',abort,{once:true});
    xhr.open('POST',`/api/ncm/convert?filename=${encodeURIComponent(file.name)}`);
    xhr.setRequestHeader('Content-Type','application/octet-stream');
    xhr.setRequestHeader('X-Sound-Sketch','1');
    if(token)xhr.setRequestHeader('X-Sound-Sketch-Token',token);
    xhr.timeout=10*60*1000;
    xhr.upload.onprogress=e=>{if(e.lengthComputable)onProgress(e.loaded/e.total);};
    xhr.onload=()=>{
      try {const data=JSON.parse(xhr.responseText);if(xhr.status>=200&&xhr.status<300)resolve(data);else reject(new Error(data.error||'NCM 转换失败'));}
      catch{reject(new Error('服务返回了无法识别的响应'));}
    };
    xhr.onerror=()=>reject(new Error('上传中断，请检查连接后重试'));
    xhr.ontimeout=()=>reject(new Error('转换超时，请重试'));
    xhr.onabort=()=>reject(new DOMException('已取消上传','AbortError'));
    xhr.onloadend=()=>signal?.removeEventListener('abort',abort);
    xhr.send(file);
  });
}
