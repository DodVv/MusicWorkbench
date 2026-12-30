from pathlib import Path
import os,hashlib,zipfile,re,time
base=Path(__file__).resolve().parents[1]
release=base.parent/'Release'
release.mkdir(exist_ok=True)
archive=release/'MusicWorkbench-V7-Windows-x64.zip'
stage=base/'MusicWorkbench'
expected={'Engine','MusicWorkbench.exe','使用说明.txt','第三方组件.txt'}
assert set(x.name for x in stage.iterdir())==expected
checked=set()
summary=[]
def sha(file):
    with file.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED,compresslevel=4) as z:
    idx=[]
    for i,file in enumerate(sorted(stage.rglob('*'))):
        if not file.is_file():continue
        rel=file.relative_to(base).as_posix()
        if '/torch/include/' in rel or '__pycache__' in rel or file.suffix.lower() in ['.pyc','.pyo']:continue
        assert not file.is_symlink()
        assert not re.search(r'/(var|projects|jobs|drafts|\.drafts|WebView|\.git|\.venv|\.cache|sketch|scores)/',rel),rel
        assert file.suffix.lower() not in ('.mp3','.ogg','.aif','.wav','.flac','.mp4','.mov','.aac','.webm','.avi','.mid','.midi','.gp','.gp5','.mkv','.wma','.db','.sqlite','.log','.ncm','.env'),rel
        assert not re.search('wxid_|wechatliaotian|373fe5ba|administrator',rel,re.I),rel
        if len(rel)>150 and ('/licenses/' in rel or '/LICENSE' in rel):
            short='MusicWorkbench/Engine/licenses/'+str(len(idx)+1).zfill(4)+'.txt'
            idx.append(short+'    '+rel)
            rel=short
        if len(rel)>180:print('long path',rel,flush=True)
        assert rel.casefold() not in checked,rel
        checked.add(rel.casefold())
        z.write(file,rel)
        summary.append((file.stat().st_size,rel))
        if len(checked)%3000==0:print('packed',len(checked),flush=True)
    if idx:z.writestr('MusicWorkbench/Engine/licenses/INDEX.txt','\n'.join(idx))
print('packed bytes',archive.stat().st_size,'raw',sum(size for size,r in summary),'max path',max(map(len,checked)),flush=True)
digest=sha(archive)
(archive.with_suffix('.zip.sha256')).write_text(digest+'  '+archive.name+'\n',encoding='ascii')
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    print('zip crc PASS',len(z.infolist()),digest,flush=True)
