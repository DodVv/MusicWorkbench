from pathlib import Path
import re,json
base=Path(__file__).resolve().parents[1]
prod=base/'MusicWorkbench'
def patch(file,fn):
    p=base/file
    text=p.read_text('utf8')
    out=fn(text)
    if text!=out:p.write_text(out,encoding='utf8',newline='\n')
patch('src/smoke.py',lambda x:x.replace('score/guitar1.pdf','score/all.pdf'))
patch('src/stage.py',lambda x:x.replace(",'images','torchgen'",",'images'"))
pre='MusicWorkbench/Engine/sound-sketch/'
def desktop_text(t):
    t=t.replace('E:\\\\MusicWorkbench\\\\runtime\\\\torch\\\\hub','Engine\\\\runtime\\\\torch\\\\hub').replace('<code>Fretveil\\\\models</code>','<code>Engine\\\\Fretveil\\\\models</code>')
    return t.replace('双击 Guitar.cmd 后再点重新连接。','请重启桌面工作台。').replace(r'请双击 E:\\MusicWorkbench\\Start.cmd，页面将自动重连。','请保存后重新打开桌面工作台。').replace('运行 Python 启动脚本后可使用分离与导出。','请重启工作台后再使用分离与导出。').replace('请运行启动脚本后再试','请重新打开工作台后再试').replace('请使用启动脚本打开网页','请重启工作台').replace('请等任务完成后依次运行 Stop.cmd、Start.cmd','请等任务完成后重新打开桌面工作台').replace('请从 MusicWorkbench 的 Start.cmd 启动两个服务','请重新打开 MusicWorkbench.exe').replace('电吉他单音 Solo · 实验','电吉他单音 Solo · V7').replace("      add('lead','识别模式',lead);","      lead.value='lead';\n      add('lead','识别模式',lead);")
for f in ['public/index.html','public/score-options.js','public/api.js','public/app.js','score_bridge.py']:
    patch(pre+f,desktop_text)
def trim(s):
    if '    def _as_mp3(' in s:s=s[:s.index('    def _as_mp3(')]+s[s.index('    def cancel(self,'):]
    s=s[:s.index('    def _prepare_input(')]+'    def _prepare_input(self, job):\n        return self.source(job)\n\n'+s[s.index('    def cache(self,'):]
    return s
patch(pre+'server.py',trim)
helptext="""MusicWorkbench V7   |   Windows 10 / 11 x64

欢迎使用吉他扒谱与分轨工作台

1. 将整个文件夹解压到本地短路径，双击 MusicWorkbench.exe。请保留旁边的 Engine 文件夹。
2. 选择「带伴奏的录音」并导入音视频即可分轨并扒谱。已经有吉他独奏或单独的吉他轨时，选「独奏或已有吉他轨」直接扒谱。
3. 默认使用电吉他单音 Solo V7。双音、和弦或多把吉他请展开「扒谱参数」，切换到常规模式。
4. 对照视频复听，按需要调整音高、品位、时值。保存版本后可导出 Guitar Pro、MIDI 或 PDF。局部重扒按小节另存版本。
5. 退出前请等待任务完成并保存修改。再次打开会显示本机的作品。

支持普通 MP4、MOV、MP3、WAV、FLAC 等文件。单文件导入上限 512 MB，单次扒谱 1 秒至 20 分钟。请使用有权处理的素材。本发行版不含加密音乐格式转换。
已带 CPU 五轨分离模型 htdemucs_6s、Basic Pitch 和 CREPE Tiny。其他可选分轨权重不在包内。软件按本机算力运行，首次加载可能需要一两分钟。自动扒谱适合作为可以编辑的初稿。
音视频导入、模型推理和导出均在本机执行。粘贴在线链接等功能另需联网。软件使用本机回环端口，无需账户或 API 密钥。

建议使用 16 GB 内存，解压和音频处理预留 8 GB 以上磁盘空间。需要 .NET Framework 4.8 及 Microsoft Edge WebView2 Runtime。缺少时使用微软官方安装程序。
https://developer.microsoft.com/microsoft-edge/webview2/
若缺少系统运行库可从微软获取 Visual C++ 2015–2022 x64 运行库。安装前请核对来源。不要关闭安全防护。
请避免在压缩包内直接点击程序。若启动失败，优先检查文件是否解压完整、目录是否过长、磁盘空间是否足够。可查看作品数据目录的 startup.log。

作品、草稿和引擎缓存在当前用户的 %LOCALAPPDATA%\\MusicWorkbench\\DesktopV7 下。可在窗口底部打开。程序文件与作品分开存放，移除应用前请备份重要作品。移除软件只需退出后删除本应用文件夹及自己创建的快捷方式，作品会保留。
本地服务只在桌面窗口运行期间启动。操作系统可能提示发布者未经验证，本版本未签名。只从可信来源获取软件。
"""
(prod/'使用说明.txt').write_text(helptext,'utf-8-sig')
notes="""MusicWorkbench V7 — 组件说明

本桌面版包含经修改的 Fretveil 1.4.0，原作者 Kloping。
原项目 https://github.com/hey-kloping/Fretveil
桌面集成、分轨交接、Solo 分析和校谱交互为此版本增加或调整的功能。
所附组件的版权和各自许可证由原权利人保留。

Engine/webview  Microsoft WebView2 SDK 1.0.3650.58，含 LICENSE.txt、NOTICE.txt
Engine/runtime/py312、py313  Python 解释器及其 LICENSE.txt。依赖与版权文件见各自 Lib/site-packages 子目录。
Engine/runtime/node  Node.js，含 LICENSE
Engine/runtime/ffmpeg  FFmpeg 8.1.2 essentials 64-bit。独立调用的未修改命令行程序，GPL v3。完整版本号、来源和编译配置见该目录的 README.txt 与 LICENSE。
发布者 https://www.gyan.dev/ffmpeg/builds/
对应核心源码 https://github.com/FFmpeg/FFmpeg/tree/38b88335f9
Engine/runtime/torch  Demucs 六声部权重，用于生成五轨。分轨模型说明及许可见 Engine/Fretveil/models/demucs
Engine/Fretveil/models  Basic Pitch ONNX、torchcrepe 0.0.24 Tiny、GeneralUser GS。许可见同目录 LICENSE-basic-pitch、LICENSE-torchcrepe、GeneralUser-LICENSE.txt
Engine/Fretveil/static  字体、图标的授权文件见本目录和 fonts
Engine/Fretveil/node_modules  alphaTab、PDFKit、SpessaSynth Core 等，许可及对应版本见各包的 LICENSE、package.json 和 Engine/Fretveil/package-lock.json
"""
(prod/'第三方组件.txt').write_text(notes,'utf-8-sig')

