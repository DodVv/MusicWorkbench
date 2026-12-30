from pathlib import Path
import os,sys,subprocess,tempfile,secrets,urllib.request,urllib.parse,json,time,contextlib,socket
base=Path(__file__).resolve().parents[1]
engine=Path(sys.argv[1]).resolve()/'Engine'
def freeport():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]
web=freeport();score=freeport()
while web==score:score=freeport()
def api(port,url,data=None,binary=False):
    req=urllib.request.Request(f'http://127.0.0.1:{port}/api/{url}',data=data,headers={'X-Sound-Sketch':'1','Content-Type':'application/octet-stream'})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=50) as r:
        return r.read() if binary else json.load(r)
with tempfile.TemporaryDirectory(prefix='检测 ',dir=base) as data,contextlib.ExitStack() as stack:
    children=[]
    for ver,wd,args in [('py312','Fretveil',['run.py','--port',str(score)]),('py313','sound-sketch',['server.py','--port',str(web),'--data-dir',data+'/sketch'])]:
        pydir=engine/'runtime'/ver
        env=dict(os.environ,PYTHONUTF8='1',MW_ROOT=data,MW_SECRET='check-'+secret if children else 'check-'+(secret:=secrets.token_hex(32)),MW_WEB_PORT=str(web),MW_SCORE_PORT=str(score),MW_MANAGED='1',PYTHONDONTWRITEBYTECODE='1',PYTHONNOUSERSITE='1',OMP_NUM_THREADS='4',MKL_NUM_THREADS='4',TORCH_HOME=str(engine/'runtime/torch'))
        env['PATH']=os.pathsep.join(str(x) for x in (engine/'runtime/ffmpeg/bin',engine/'runtime/node',pydir,Path(os.environ['SystemRoot'])/'System32',os.environ['SystemRoot']))
        for k in ['PYTHONPATH','PYTHONHOME','NODE_PATH','NODE_OPTIONS','FFMPEG_PATH']:env.pop(k,None)
        log=stack.enter_context((base/('test-'+wd+'.log')).open('wb'))
        proc=subprocess.Popen([str(pydir/'python.exe'),'-B','-X','utf8','-u',*args],cwd=engine/wd,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        children.append(proc)
        stack.callback(proc.wait,10)
        stack.callback(proc.terminate)
    for i in range(100):
        assert all(c.poll() is None for c in children),'engine failed'
        try:
            if api(web,'score-health')['ready']:break
        except OSError:pass
        time.sleep(1)
    else:raise RuntimeError('timeout')
    assert not api(score,'studio')['projects']
    print('Connected',web,score,flush=True)
    body=(base.parent/'checks/carrier.mp4').read_bytes()
    submit=api(web,'jobs?filename=carrier.mp4&model=htdemucs_6s&score='+urllib.parse.quote(json.dumps({'bpm':90,'lead':True})),body)
    print('submitted',submit['id'],flush=True)
    prior=None
    for _ in range(165):
        job=api(web,'jobs/'+submit['id'])
        if prior!=job['status']:print(job['status'],job['message'],flush=True);prior=job['status']
        assert job['status']!='failed',job['message']
        record=job.get('scores',{}).get('guitar') or {}
        if record.get('id'):break
        assert record.get('phase')!='failed',record
        time.sleep(1)
    assert len([s for s in job['stems'] if not s.get('experimental')])==5
    sid=record['id']
    prior=''
    for _ in range(145):
        state=api(score,'status/'+sid)
        if prior!=state['message']:print(state['message'],flush=True);prior=state['message']
        if state['state']=='done':break
        assert state['state']=='working',state
        time.sleep(1)
    song=api(score,'projects/'+sid)
    assert song['soloAnalysis']['version']==7 and song['soloAnalysis']['crepe'] and song['native']
    print('verified',len(song['notes']),'notes V7, CREPE, 5 channels',flush=True)
    for name,magic in [('score.gp',b'PK'),('score.gp5',b'\x18'),('score/guitar1.mid',b'MThd'),('score/all.pdf',b'%PDF')]:
        buf=api(score,'projects/'+sid+'/'+name,binary=True)
        print(name,len(buf),buf[:8],flush=True)
        assert buf.startswith(magic)
    print('PASS')

