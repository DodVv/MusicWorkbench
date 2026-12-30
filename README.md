<img src="docs/musicworkbench-logo.png" alt="MusicWorkbench MW 标志" width="144">

# MusicWorkbench V7

MusicWorkbench 是 Windows 本地音频分轨与电吉他 Solo 扒谱工作台。导入本地视频后，可以从独奏直接生成六线谱，也可以先从带伴奏的录音中分离吉他轨。生成的谱可以对照原视频校对，再导出为 Guitar Pro、MIDI 或 PDF。

## 下载 Windows 版

[下载 V7.0.1 Windows 64 位安装包（EXE，约 482 MB）](https://github.com/DodVv/MusicWorkbench/releases/download/v7.0.1/MusicWorkbench-V7-Setup-x64.exe)

[下载免安装版（ZIP）](https://github.com/DodVv/MusicWorkbench/releases/download/v7.0.1/MusicWorkbench-V7-Windows-x64.zip) · [查看发布页和 SHA-256 校验文件](https://github.com/DodVv/MusicWorkbench/releases/tag/v7.0.1)

![MusicWorkbench V7 桌面版吉他扒谱界面，显示两种导入方式、选择文件和直接扒谱按钮](docs/windows-guitar-workbench.jpg)

## 安装和启动

1. 在 Windows 10 或 Windows 11（64 位）上双击下载的 `MusicWorkbench-V7-Setup-x64.exe`，选择安装目录，点击「开始安装」。
2. 安装完成后点击「打开工作台」。如果勾选了「创建桌面快捷方式」，以后也可以从桌面启动。
3. 使用免安装 ZIP 时，先把整个压缩包解压到本地短路径，再双击 `MusicWorkbench.exe`。请保留程序旁边的 `Engine` 文件夹。

安装包已内置 Python、FFmpeg 和本地模型。程序依赖 .NET Framework 4.8 和 Microsoft Edge WebView2 Runtime。启动时如提示缺少 WebView2，请安装微软的 Evergreen 运行时，再重新打开工作台。[微软官方下载页](https://developer.microsoft.com/microsoft-edge/webview2/)

如果已安装旧版，请先关闭旧版工作台。新版默认安装到独立的程序目录，作品和草稿仍可在新版打开。

当前安装包未签名，Windows 可能提示发布者未经验证。可在发布页下载对应的 `.sha256` 文件，核对下载文件的 SHA-256。

## 导入视频并生成吉他谱

1. 打开左侧「吉他扒谱」，在「导入音频或视频」里选择适合素材的方式。

   | 视频内容 | 选择方式 | 提交任务 |
   | --- | --- | --- |
   | 电吉他独奏，或已经分离出的吉他轨 | **独奏或已有吉他轨** | **直接扒谱** |
   | 吉他和伴奏、鼓或其他乐器混在一起 | **带伴奏的录音** | **分轨并扒谱**，程序会自动选取吉他轨 |

2. 点击「选择文件」，或把本地视频拖进导入区。支持 MP4、MOV、MKV 等视频，也支持 WAV、FLAC、MP3 等音频。单文件上限为 512 MB，单次扒谱时长为 1 秒至 20 分钟。
3. 电吉他单音独奏可直接使用默认的 **Solo V7**。如果素材含双音、和弦或多把吉他，展开「扒谱参数」切换至常规模式，再点击对应的扒谱按钮。
4. 在右侧「处理队列」查看进度。任务完成后，在吉他扒谱页打开生成的六线谱。首次加载模型可能需要一两分钟，带伴奏的视频还需要等待分轨。
5. 对照原视频复听，按需要调整音高、弦品和时值。保存版本后，在校谱页导出 Guitar Pro（GP 或 GP5）、MIDI 或 PDF。

本地文件的处理和导出都在电脑上完成。作品和草稿保存在 `%LOCALAPPDATA%\MusicWorkbench\DesktopV7`，可以从桌面窗口底部的「作品数据目录」打开。

## 目录

| 目录 | 用途 |
| --- | --- |
| Fretveil | 音高与指法分析、谱编辑、导出 |
| sound-sketch | 本地工作台、分轨任务及扒谱接口 |
| desktop_app/app | 分轨与导出所需的共享模块 |
| DesktopBuild-v7/src | Windows 桌面壳、安装程序源码和本地打包脚本 |

打包脚本依赖开发机上预先准备好的运行时、模型、构建依赖和合成测试素材。Release 提供可直接使用的构建产物。第三方组件及其许可见「第三方组件.txt」和各组件附带的文件。
