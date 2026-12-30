# MusicWorkbench V7

Windows 本地音频分轨与电吉他 Solo 扒谱工作台。可以导入普通音视频、分离吉他轨、校对六线谱并导出 Guitar Pro、MIDI 或 PDF。

## 安装使用

在 [V7.0.0 Release](../../releases/tag/v7.0.0) 下载 Windows 64 位安装程序，双击后选择「开始安装」。便携 ZIP 需要完整解压，然后双击 MusicWorkbench.exe。安装包内置运行环境和模型，使用说明列出了 Windows 系统组件要求。

## 目录

| 目录 | 用途 |
| --- | --- |
| Fretveil | 音高与指法分析、谱编辑、导出 |
| sound-sketch | 本地工作台、分轨任务及扒谱接口 |
| desktop_app/app | 分轨与导出所需的共享模块 |
| DesktopBuild-v7/src | Windows 桌面壳、安装程序源码和本地打包脚本 |

打包脚本依赖开发机上预先准备好的运行时、模型、构建依赖和合成测试素材。Release 提供可直接使用的构建产物。第三方组件及其许可见「第三方组件.txt」和各组件附带的文件。
