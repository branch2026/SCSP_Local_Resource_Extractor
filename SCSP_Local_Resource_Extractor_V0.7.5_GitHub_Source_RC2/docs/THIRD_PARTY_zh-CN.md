# 上游来源、第三方依赖与手动补齐

根目录 LICENSE 保留原 GPL-3.0 文本，source/upstream/LICENSE 及工具原有许可、来源信息保留。下表是原有来源及实际版本，**并非全部第三方二进制的再分发条件已独立核验。**

完整发行候选包仅供本地实机检查；GitHub 源码候选包暂不附52个原包 EXE/DLL。源码包可启动和浏览索引，但相应转换器功能在补齐前不可用。

| 组件 | 来源及实际版本 | 作用与位置 |
|---|---|---|
| AssetStudioMod | [发行页](https://github.com/aelurum/AssetStudioMod/releases)，现有 CLI 报 0.19.0.0/net472/Windows x86/x64 | source/upstream/tools/AssetStudioMod/cli/AssetStudioModCLI_net472_win32_64/ |
| AssetRipper | [2.0.0](https://github.com/AssetRipper/AssetRipper/releases/tag/2.0.0) | source/upstream/tools/AssetRipper/2.0.0/ |
| vgmstream | [r2117](https://github.com/vgmstream/vgmstream/releases/tag/r2117) | source/upstream/tools/vgmstream/r2117/ |
| NAudio | [原项目](https://github.com/naudio/NAudio)，csproj 指定2.2.1 | Build_Listen_Player.bat 编译 source/listen_player/ 到 tools/ListenPlayer/ |
| Direct2D | Windows SDK / MSVC C++17 | Build_Image_Viewer.bat 编译本项目 source/image_viewer_native/native_viewer.cpp |
| Python 依赖 | requirements-optional.txt | Setup_Optional_Dependencies.bat 安装 Pillow、UnityPy、lz4、cryptography 至项目 .venv |

## 1. 来源与文件核验


- AssetRipper 原来源记录在 source/upstream/tools/AssetRipper/PROVENANCE.json；使用过用户提供原始档案，已记录档案与文件哈希，但未独立对照官方发行哈希。
- AssetStudioMod 来源在 source/upstream/tools/AssetStudioMod/SOURCE.md；现存档案有 SHA-256，精确发行 URL/commit 尚未记录。保留 MIT 文本，依赖各有适用许可。
- vgmstream 保留原 COPYING、README.md、USAGE.md 和 docs/V060_DECODER_PROVENANCE.json；FFmpeg 等 codec DLL 亦需分别核验。
- 源码包保留 C# 桥接源码、配置及原许可，不假定任意新版本 DLL 兼容。

## 2. 源码包补齐（用户从可信来源自行取得）

### AssetRipper 2.0.0

Unity 工程与动作恢复使用 Windows x64 Free 版。完整解压至 source/upstream/tools/AssetRipper/2.0.0/，最少包含 AssetRipper.GUI.Free.exe、capstone.dll；保留附属文件和许可。不能拿其他版本/Premium 版冒充验收对象。

### AssetStudioMod（人物与场景 FBX）

将对应 Windows .NET Framework 4.7.2 CLI 完整发行解压至表列目录。需 AssetStudioModCLI.exe、AssetStudio.dll、AssetStudioUtility.dll、AssetStudioFBXWrapper.dll、Newtonsoft.Json.dll、runtimes/win-x64/native/ 内 FBX 和 Texture2DDecoder 等 DLL。不要单独从陌生网站下载缺失 DLL。

原项目自带 SCSPModelFbx.cs / SCSPSceneFbx.cs。完整候选已有同版 bridge EXE；公开源码候选不附二进制。以下是按原 build_model_helper.py 方式的候选构建命令，需相同 CLI 依赖与系统 .NET Framework x64 csc.exe：

```powershell
.\.venv\Scripts\python.exe .\source\upstream\build_model_helper.py
Push-Location .\source\upstream\tools\AssetStudioMod\cli\AssetStudioModCLI_net472_win32_64
try {
  & "$env:SystemRoot\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:exe /out:SCSPSceneFbx.exe /r:AssetStudio.dll /r:AssetStudioUtility.dll /r:AssetStudioFBXWrapper.dll /r:Newtonsoft.Json.dll SCSPSceneFbx.cs
  if ($LASTEXITCODE -ne 0) { throw "Scene bridge build failed." }
} finally { Pop-Location }
```

场景桥接新构建命令本轮未在 Windows 执行，不保证与旧 EXE 字节相同；需实机等效验证和准确锁定上游发行。私人测试可使用原验收完整包已匹配的 bridge 目录。

### vgmstream

r2117 Windows CLI 完整解压至 source/upstream/tools/vgmstream/r2117/。实际检查12个文件：
vgmstream-cli.exe、avcodec-vgmstream-59.dll、avformat-vgmstream-59.dll、avutil-vgmstream-57.dll、libatrac9.dll、libcelt-0061.dll、libcelt-0110.dll、libg719_decode.dll、libmpg123-0.dll、libspeex-1.dll、libvorbis.dll、swresample-vgmstream-4.dll。另有 COPYING、README.md、USAGE.md。禁止混用不同版本的 DLL。

### 查看器、试听

Build_Image_Viewer.bat 需 VS C++ x64 和 SDK；无需安装 VS 即可使用 CPU 回退。可信预编译同版 native helper 运行时不再需要编译器，仍需 Windows 实机确认。Build_Listen_Player.bat 需 .NET9 SDK 和 NuGet；framework-dependent 产物需要相应 .NET9 Runtime，保留整个输出目录。勿复制旧版 CSV2 查看器。

## 3. 公开再分发前

逐组件确认：精确上游 release/commit、原始官方档案与哈希；适用许可、版权声明、对应源码/构建方式和传递依赖。尤其 AssetRipper GPL、AssetStudioMod 中 FBX/FMOD 与其他 DLL、vgmstream 中 codec DLL，以及 NAudio 构建产物。已有根 GPL 文本不自动覆盖所有组件。现有第三方二进制在原开发版中使用，不代表已完成公共分发检查。若条件未核验，先准备仅源码发行并注明功能限制；完整候选包勿公开发放。
