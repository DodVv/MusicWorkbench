"""Build from local audited trees, excluding user-generated files."""
from pathlib import Path
import shutil,hashlib,sys,re,json,os
from PIL import Image,ImageDraw
here=Path(__file__).resolve().parents[1]
root=here.parent
out=here/'MusicWorkbench'
engine=out/'Engine'
deps=here/'deps'
if engine.exists():raise SystemExit('Use a fresh output folder')
engine.mkdir(parents=True)
def copy(src,dst=None):
    src=root/src
    dst=engine/(dst or src.relative_to(root))
    if src.is_symlink() or not src.is_file():raise ValueError(src)
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(src,dst)
def tree(src,dst=None,skip=()):
    src=root/src
    for base,dirs,files in os.walk(src):
        base=Path(base)
        dirs[:]=[d for d in dirs if d not in ('__pycache__','.git','.bin','.cache','.pytest_cache') and d not in skip and not (base/d).is_symlink()]
        for name in files:
            if name.endswith(('.pyc','.pyo','.pdb','.whl','.a','.lib','.log','.tmp')) or name in ('direct_url.json','RECORD','.DS_Store','_virtualenv.py') or name.endswith('.pth'):continue
            if base==src and name in skip:continue
            copy(base/name,Path(dst or src.relative_to(root))/(base/name).relative_to(src))
def patch(name,fn):
    file=engine/name
    old=file.read_text('utf8')
    new=fn(old)
    assert new!=old,name
    file.write_text(new,'utf8',newline='\n')
for ver,venv in [('py312','Fretveil'),('py313','desktop_app')]:
    base=Path('runtime')/ver
    for f in (root/base).glob('*'):
        if f.suffix.lower() in ('.txt','.dll') or f.name=='python.exe':copy(f)
    tree(base/'DLLs')
    tree(base/'Lib',skip={'test','tests','idlelib','tkinter','ensurepip','turtledemo','venv','site-packages'})
    pkg=Path(venv)/'.venv/Lib/site-packages'
    excludes={'pip','PySide6','shiboken6','_sounddevice_data','sounddevice.py','_sounddevice.py',
              '_distutils_hack','distutils-precedence.pth','images'}
    for path in (root/pkg).iterdir():
        l=path.name.lower()
        if l.startswith(('pyside6','shiboken6','pip-','sounddevice-')):excludes.add(path.name)
    tree(pkg,base/'Lib/site-packages',excludes|{'test','tests','__tests__','testing_data'})
    for f in (root/'desktop_app/.venv/Lib/site-packages/PySide6').glob('msvcp*.dll'):
        copy(f,base/f.name)
    print('ready',ver,flush=True)
for sub in ['runtime/node','runtime/ffmpeg','Fretveil/node_modules','Fretveil/static','Fretveil/studio','sound-sketch/public']:
    tree(sub)
for f in ['nmp.onnx','LICENSE-basic-pitch','BASIC-PITCH.md','GeneralUser-GS.sf2','crepe-tiny.pth','LICENSE-torchcrepe','fetch.py','__init__.py','demucs/README.md','demucs/LICENSE']:
    copy('Fretveil/models/'+f)
copy(deps/'GeneralUser-LICENSE.txt','Fretveil/models/GeneralUser-LICENSE.txt')
copy('runtime/torch/hub/checkpoints/5c90dfd2-34c22ccb.th')
for f in ['run.py','package.json','package-lock.json','README.md','requirements-solo.txt']:
    copy('Fretveil/'+f)
for f in ['server.py','score_bridge.py','config.json']:copy('sound-sketch/'+f)
for f in ['__init__.py','export_worker.py','constants.py','separation_engine.py']:copy('desktop_app/app/'+f)
patch('desktop_app/app/export_worker.py',lambda x:x.split('from PySide6')[0]+
    'from .separation_engine import _find_ffmpeg\nSTEM_EXTS = (".flac", ".wav")\n\nclass ExportWorker:\n'+x.split('class ExportWorker(QThread):\n')[1].split('    def run(self):')[0].replace('        self.signals = ExportSignals()','').replace('        super().__init__()',''))
patch('Fretveil/studio/solo_v6.py',lambda x:x.replace("'desktop_app'/'.venv'/'Scripts'/'python.exe'","'runtime'/'py313'/'python.exe'"))
# Keep the desktop share build limited to unprotected media.
def media(x):
    x=x.replace('from ncm_decoder import NCMDecodeError, decode_ncm','').replace(', ".ncm")',')').replace(' 或网易云 NCM 音频',' 音频或 MP4 视频')
    x=x[:x.index('    def convert_ncm(')]+'    def convert_ncm(self,*args):\n        raise APIError("请选择普通音频或视频文件。",400)\n\n'+x[x.index('\n    def ',x.index('    def convert_ncm(')+8):]
    return x.replace('decode_ncm(', 'self.convert_ncm(').replace('except NCMDecodeError','except ValueError')
patch('sound-sketch/server.py',media)
patch('sound-sketch/public/index.html',lambda x:x.replace('；网易云 NCM 拖入后直接转 MP3','').replace(',.ncm','').replace('MusicWorkbench · 分轨与吉他谱','MusicWorkbench V7 · 分轨与吉他谱'))
patch('sound-sketch/public/app.js',lambda x:x.replace('|ncm)',')').replace('和 NCM 转换文件','').replace('网页端的任务','本机任务'))
# Subprocess workers inherit no console from the GUI and do not open a terminal per export.
for v in ['py312','py313']:
    f=engine/'runtime'/v/'Lib/site-packages/sitecustomize.py'
    f.write_text('import subprocess\n_base = subprocess.Popen\nclass _Windowless(_base):\n    def __init__(self,*a,**kw):\n        if not kw.get("creationflags"):kw["creationflags"]=subprocess.CREATE_NO_WINDOW\n        super().__init__(*a,**kw)\nsubprocess.Popen=_Windowless\n',encoding='utf8')
web=deps/'webview'
for f in [web/'lib/net462/Microsoft.Web.WebView2.Core.dll',web/'lib/net462/Microsoft.Web.WebView2.WinForms.dll',
          web/'runtimes/win-x64/native/WebView2Loader.dll',web/'LICENSE.txt',web/'NOTICE.txt']:
    copy(f,'webview/'+f.name)
img=Image.new('RGBA',(256,256))
dr=ImageDraw.Draw(img)
dr.rounded_rectangle((6,6,250,250),radius=51,fill='#17292B',outline='#345356',width=6)
for i,h in enumerate((40,79,124,85,156,98,56)):
    x=44+i*26
    dr.rounded_rectangle((x,130-h//2,x+14,130+h//2),7,fill='#92E0C3' if i!=4 else '#FFBF7E')
img.save(here/'src/studio.ico',sizes=[(i,i) for i in [16,24,32,48,64,128,256]])
files=[f for f in engine.rglob('*') if f.is_file()]
print('files',len(files),'bytes',sum(f.stat().st_size for f in files),'longest',max((len(str(f.relative_to(out))),str(f.relative_to(out))) for f in files))
print('media',[(str(f.relative_to(out)),f.stat().st_size) for f in files if f.suffix.lower() in ('.mp4','.mov','.wav','.mp3','.ogg','.flac','.mid','.gp','.gp5','.mkv','.avi')][:20])
