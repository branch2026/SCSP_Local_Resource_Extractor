# SCSP Local Resource Extractor 完整使用教程（V0.7.5）

> 本文以 Windows DMM 版已验收的 V0.7.5-dev_GUI_Preview 为准。软件读取本地缓存，不联网下载游戏资源。所有专用导出依赖真实资源、正确索引和对应转换器；不要将测试 fixture 当游戏数据。

## 目录

1. [首次安装与启动](#1-首次安装与启动)
2. [准备数据与导入](#2-准备数据与导入)
3. [分类、查询与通用提取](#3-分类查询与通用提取)
4. [人物与装扮及 FBX](#4-人物与装扮及-fbx)
5. [场景库](#5-场景库)
6. [动作与口型](#6-动作与口型)
7. [歌曲动作及 VMD](#7-歌曲动作及-vmd)
8. [音频、试听、指定音轨](#8-音频试听指定音轨)
9. [图片/贴图](#9-图片贴图)
10. [导出结果、更新及故障排查](#10-导出结果更新及故障排查)

## 1. 首次安装与启动

### 1.1 下载并解压

选择发行说明中对应的包。完整候选包自带此前验收使用的第三方转换工具；源码包不包括这些 EXE/DLL，请按 [第三方依赖](THIRD_PARTY_zh-CN.md) 准备。两个包均不是安装器，不把项目写入系统注册表。推荐单独解压到例如 `D:\Tools\SCSP_Local_Resource_Extractor_V075`；不要在压缩包内部运行。在有写权限的目录内，并保留子目录结构。

此处路径只是教程示例，不要求 D 盘符。游戏 D 缓存是文件夹名称，与 D 盘没有关系。

### 1.2 准备 Python

从 [Python 官方网站](https://www.python.org/downloads/windows/) 安装 64 位 Python 3.10+，保留 Tcl/Tk、pip、venv；使用 Python Launcher（py）或 PATH 中的 python。不要手动安装到别的项目虚拟环境。可以在 PowerShell 检查：

```powershell
py -3 --version
py -3 -c "import tkinter; print(tkinter.TkVersion)"
```

如果机器只有 python 命令，可执行对应的 `python --version`。

### 1.3 一次性安装项目依赖

双击 `Setup_Optional_Dependencies.bat`。等待出现安装成功提示。它会在**本项目内**创建 .venv，并安装 Pillow、UnityPy、lz4、cryptography；不使用 pip --user。名称虽然是 Optional Dependencies，但当前版本主界面直接依赖 Pillow，不能跳过首次准备。pip 下载和升级可能需要联网。已有 Qt/Blender Python 环境不等同于本项目环境。

检查：

```powershell
.\.venv\Scripts\python.exe -c "import sys, tkinter, PIL, UnityPy, lz4.frame, cryptography; print(sys.version, sys.prefix)"
```

若安装失败，用 setup-latest.log 定位错误。若 .venv 损坏，关闭程序、仅重命名本项目 .venv 为 .venv-old，再运行 Setup；不要删除其他 Python 环境或游戏资源。

### 1.4 启动

双击 Run.bat。第一次没有 native 查看器 EXE 时会尝试本地编译；若没有 Visual Studio 2022 C++ x64 工具链，正常进入 CPU 回退，不妨碍主程序。编译脚本不自动安装 Visual Studio，新用户不需要为了 CPU 查看器安装 VS。已有 VS 时可手动运行 Build_Image_Viewer.bat，成功标记为 Direct2D image viewer built。不要将旧版 CSV2 native helper 复制进本版 CSV3 程序。完整硬件路径见第9节。

首次可能出现未导入资源的空界面，这是正确行为；**每次启动手动导入索引和主数据，不自动读取先前的索引**。本地缓存目录和导出目录偏好会保存，已构建且哈希/契约匹配的 SQLite 数据库可以复用。

### 1.5 首次试听（可选）

WAV 导出和试听不同。只导出 WAV 不需要此步骤。需要试听时，安装 .NET 9 SDK x64（仅 Desktop Runtime 不足以编译），双击 Build_Listen_Player.bat，等待 NuGet 恢复及编译完成。生成 `tools\ListenPlayer\SCSPListenPlayer.exe` 及依赖。保留完整生成目录；不能只复制 EXE。已有已验证且兼容的组件可以复用。SDK 可不用于普通运行，但 framework-dependent 成果需要相应 .NET 9 运行时。

## 2. 准备数据与导入

| 输入 | 来源 | 内容 |
|---|---|---|
| 资源索引 | [SCSP Resource Indexer](https://github.com/branch2026/SCSP_Resource_Indexer) | scsp-index.json 或同格式含 entries 数组的 JSON |
| 主数据输出 | [SCSP Master Data Extractor](https://github.com/branch2026/SCSP_Master_Data_Extractor) | 完整输出目录；至少 character-data.json、wardrobe-data.json、export-manifest.json；若有 song-names.json 一并保留 |
| 本地缓存 | DMM 版已下载游戏数据 | 游戏 D 文件夹，不是游戏安装 EXE 或单个资源 |
| 导出位置 | 自行选择 | 与游戏 D 缓存分离、空间充足的目录 |

1. 在 Resource Indexer 中生成目标游戏对应索引。不要使用样例索引或旧资源表冒充当前完整索引。
2. 通过 Master Data Extractor 取得同资源版本主数据输出（既有验收版本 V0.3.4-dev，后续输出格式须符合本工具契约）。不要手动拼接 character、wardrobe 或 manifest 文件，也不要更改其哈希/版本以绕过校验。
3. 主程序顶部「导入资源索引」→ 选择 JSON → 等待 SQLite 构建或复用。导入期间应等待完成，不重复点击。状态通常显示游戏版本、资源版本及条数；20006600 的既有验收曾为约195,513条，不是当前索引必须等于这个数字。
4. 「导入主数据目录」→ 选择包含上述 JSON 的文件夹本身 → 等待契约校验成功。只有索引时为 INDEX_ONLY；完整契约通过为 STRICT_CONTRACT。版本不匹配或文件不全时保留原会话，依据提示修正，不强行混用。
5. 「本地缓存目录」→ 默认通常为 `%USERPROFILE%\AppData\LocalLow\BNE\imasscprism\D`。如果游戏采用不同位置，主动选择真实 D 目录。
6. 「导出目录」→ 选择缓存外位置；默认为用户 Documents 下 SCSP_Local_Resource_Extractor_Exports。
7. 可选点击「刷新本地状态」。未下载资源可能仅在索引中存在；仅有索引记录不代表缓存文件已在本机。若游戏更新，使用新索引与同版本主数据重新导入。

在当前版本中，资源缓存加载、大小及校验失败不会触发游戏资源联网下载。需要缺失的数据，应通过自己正常的游戏使用流程获得。请保持游戏安装和缓存原样。

## 3. 分类、查询与通用提取

左侧三组：
- 「人物与装扮」：角色、全部装扮、服装、发型、饰品、套装。
- 「专业资源库」：人物模型库、动作库、场景库、音频库、歌曲动作。
- 「原始资源」：图片/贴图、模型/Prefab、动作/动画、音频、场景/Unity、材质/Shader、其他资源、其他语义资源。

点击分组标题展开/收起。顶部搜索可用原文件名、名称或资源编号等本模块支持的字段。角色下拉、文件类型、排序及细分分类按不同分类工作；图片/贴图的对应位置用图片子类过滤。专业资源库角色筛选是命名关联候选，不是所有项目都拥有准确的官方角色绑定。

选中「只显示本地已缓存」可减少缺失资源。点击封面查看详情；勾选多项，或「全选当前结果」（整个当前筛选列表，可能很多），「清空选择」可取消。跨分类勾选可能保留，应核对已选数量及目标类型。

- 「导出当前资源」：按当前对象原始提取，包含依赖选项按需要开启。
- 「导出已选」：通用批量提取；不等同于 PNG、WAV、FBX 或歌曲动作专用转换。
- 不同资源库有专用导出按钮。先查看确认框、目标数量/依赖，再开始。请预留足够磁盘空间；导出会保留原始资源、中间文件、结果及报告。

## 4. 人物与装扮及 FBX

1. 导入完整主数据，「人物与装扮」选择角色或指定角色编号。角色卡片用于筛选装扮；头像是资源关联结果，非必然官方默认头像。
2. 选择服装/发型/饰品/套装。饰品有基于主数据 subtype 的细分；部分仅包含贴图或外观配置，没有独立模型。
3. 右侧点击「导出当前人物部件 FBX」，或者勾选后「导出已选人物部件 FBX」。按需求设置「套装导出时包含 Head」。
4. 自定义搭配：点击部件封面 →「加入当前搭配」；打开「当前搭配 (n)」，检查部件清单；在可用模型变体中手动选择；可移除、清空；确认角色与 Head 设置，点击「导出当前搭配 FBX」。
5. 多套装批量导出可各自生成独立任务；观察成功、部分成功、失败数量。导出 FBX 后查看 fbx-job-report.json，贴图与中间文件应保留。

「人物模型库」是原始 Prefab 检索库，不承担搭配 FBX 导出入口；日常从人物与装扮进入。工具按部件导出，不自动拼接完整人物，不保证还原原版材质着色器、表情或骨骼适配。可在 Blender 等软件中进一步处理（不是程序自动完成 PMX/3D 预览）。

## 5. 场景库

1. 专业资源库 → 场景库，选择歌曲舞台或其他实际的 .unity 场景根条目。
2. 点击「导出当前场景」或勾选多项「导出已选场景」。
3. 场景导出设置中选：
   - Unity 工程（场景及资源）：需要 AssetRipper 2.0.0；恢复场景及资源，检查 scene-task/scene-project 下 Assets、ProjectSettings、Packages。
   - 单个 FBX（模型与贴图）：需要 AssetStudioMod 和对应 SCSPSceneFbx helper；主要用于静态场景后续处理，不包含动态演出。
4. 依赖完整情况下保持「允许带依赖缺项导出」关闭；只有明确知道缺项影响时再选中。缺场景根无论如何不能导出。
5. 检查每项独立 scene-job 目录、scene-job-report.json、scene-task 内最终结果。原始 Prefab/组件仍可用通用提取，不等于正式场景恢复。
6. 使用对应 Unity 版本（以实际资源/项目为准）打开恢复工程或用 Blender 导入 FBX。报告 PASS 不代表引擎内完整播放、着色器还原或可直接转换 PMX。

## 6. 动作与口型

### 6.1 Unity .anim

1. 动作库 → 主舞蹈/课程/通用/表情等面向资源族的细分，搜索资源名。
2. 点击「导出当前动作 anim」或「导出已选动作 anim」。在确认中查看实际选择与依赖。
3. 输出 motion-job，检查 motion-task/animations 内原 .anim、.meta 及 motion-job-report.json。
4. 若符合一对一命名与内部结构匹配规则，自动尝试根位移合并；成功有额外 _with_root.anim 或对应槽位文件，保留原动作。详阅 root-merge-report.json。
5. 不唯一、缺根、非 Humanoid、不兼容曲线等将保守跳过或标 PARTIAL；不猜测参数。不能把所有 Generic 动作强制转 Humanoid。

### 6.2 口型 JSON

- 通过全部资源或其他资源搜索原元音采样 .asset（例如 ambeve_all.asset 或 shineg_all.asset 是历史索引候选，不保证所有版本都有），选中后使用「导出当前口型 JSON」或批量按钮。
- 动作中确有已识别口型绑定时也可生成对应 _mouth.json。真正的 5 元音数据通过 UnityPy 结构校验；资源名称仅是候选。
- 本工具输出文件和报告，不提供 Unity/MMD 内实时口型预览，也不猜配缺失表情或元音。

## 7. 歌曲动作及 VMD

1. 专业资源库 → 歌曲动作，查看原版歌曲封面、官方名称（可关联时）及歌曲代码；搜索日文官方名或代码，例如历史数据 002_yumeas、036_shineg。
2. 点「导出当前歌曲动作」或多选曲目「导出已选歌曲动作」。
3. 歌曲动作设置：根据实际动作位选择 01/02/03/...；默认全选。只需要02和04时，取消其余站位；至少保留一个。共享身体/无编号的歌曲按实际资源族处理。
4. 根据需求决定「合并身体动作与根位移」「提取表情 JSON」「提取相机资源」「提取 Unit、Sequence 和 Timeline」；已识别口型 .asset 默认全选。推荐首次保持全部配套选中。此入口不导出歌曲 WAV 或场景。
5. 每首歌曲生成独立 song-job-时间戳。检查 song-job-report.json、外层 job.json、manifest.json、animations/、mouth/ 等，以及原始、中间任务。不得移动/扁平化内部目录。
6. 另行取得外部工具 **scsp_mmd_tools v0.2.3**（本程序未内置该工具）。在其歌曲动作 VMD 界面选择外层 song-job-时间戳 **目录**，而非 song-task、animations 或 conversions。
7. 点击「检查任务」。确认识别到实际站位、口型及配套资源，指定独立 VMD 输出目录，按原工具要求选通用骨架或相应 PMX 后进行人物动作与相机转换。将生成的 VMD 加载到 MMD 对应模型及相机进行确认。

V0.7.1 Rebuild1 曾完成多站位、相机 VMD 与 MMD 实际播放用户验收。兼容的是已验证的任务结构，不代表每首游戏歌曲必能转换。历史 001_ambeve（Ambitious Eve）共享身体且缺少转换所需的根资源，在相同索引环境中原下载器导出同样无法转换；不能强行伪造根动作。角色筛选与官方成员配置关联暂缓；主数据成员配置不等于已验证站位绑定。

## 8. 音频、试听、指定音轨

1. 音频库 → 选择需要的细分类别（如主音频、角色音轨、伴奏、剧情对白、音效或走秀音乐）。搜索资源名/可关联的官方歌曲名。歌曲封面需要本地相应图片资源。
2. 「导出当前音频 WAV」或「导出已选音频 WAV」默认导出所选音频包的全部有效音轨；ACB/AWB 按配套关系去重。同组只执行一次任务。确认输入配套与批量范围。
3. 等待 vgmstream r2117 解码，查看 audio-job、WAV 文件、音轨与 audio-job-report.json。多音轨的输出数量取决于实际包，不固定为一个。原始文件及中间解码文件保留。
4. 要试听时，先准备第1.5节的 NAudio 组件 → 点击「试听当前音频」→ 等待音轨准备。
5. 使用音轨选择下拉，播放/继续、暂停、进度条拖动、单曲循环和音量等控件。选择一个音轨后点击「导出当前音轨 WAV」只导出指定音轨，不等于全部轨导出。
6. 关闭试听窗口并等待播放器释放后，再切换或关闭主程序。出现失败根据任务报告检查本地 ACB/AWB 配对、依赖及 Windows 音频环境。

不要用未经相同音轨验收的新解码器覆盖 r2117（此前 r2168 试验后回退）。剧情 Cue 到角色归属的完整关联暂缓。

## 9. 图片/贴图

### 9.1 22项细分分类

进入「原始资源」→「图片 / 贴图」，使用顶部分类下拉；当前筛选量和搜索共同生效。

| 分组 | 分类（界面文字） |
|---|---|
| 角色与卡图 | 角色立绘、P偶像角色图标、S卡卡面及图标、角色图标及角色立绘、lesson_skillcutin_chara、producecard_picture |
| 画面与音乐 | 剧情CG、thumb、歌曲封面、music_background |
| 模型贴图 | 服装贴图、饰品贴图、发型贴图、面部/眼部贴图、身体/皮肤贴图 |
| 其他 | 舞台相关贴图、场景背景素材、商品/道具图标、成就图标、特效命名家族、常见UI命名家族、其他图片/贴图 |

分类按原名等命名规律归类，不是官方分类字段；保留原始文件名称与资源身份，未知归入其他。

### 9.2 原始分辨率 PNG

点击图片后使用「导出当前图片 PNG」；勾选多项使用「导出已选图片 PNG」。确认张数，等待，检查 image-job 中的 images/raw/decoded、image-job-report.json。PNG 来自实际原始解码，不用列表缩略图；保留原始宽高及 Alpha。解码或缓存缺失时记录失败，不生成虚假 PNG。

### 9.3 独立图片查看器

双击图片卡片打开；显示原资源文件名、原始宽×高、当前倍率、页码。
- 初始窗口按图片原始大小与工作区适应：小图不强制放大，大图初始适应可能低于100%。手动缩放100%–800%，滚轮以指针为中心。
- 放大后按住鼠标拖动查看局部；普通 Windows 窗口支持最大化/还原。
- 左右侧箭头、左右或上下方向键按打开时当前筛选顺序翻页；首尾不循环。关闭窗口或 Esc 返回主界面。
- V0.7.5 预读最多两张相邻图（64MiB 邻图额外缓存上限），新图准备过程中保留旧图及其身份；缺图时提示，不拿上一张冒充目标图。
- 极快操作可以跳过被新请求取代的中间图；重新打开/重新导入采用独立会话。
- 查看器不提供图片编辑、背景切换、专用全屏或窗口内部导出；请回到主窗口导出 PNG。

### 9.4 Direct2D 与 CPU 回退

Windows native helper 成功构建且硬件目标可用时使用 Direct2D；失败自动 CPU 回退。日志可见 Direct2D hardware target ready、INFO ui_style=Fix1；CPU 回退会在状态栏标示。正常 GPU 状态栏无需显示 Direct2D 字样。

可在 PowerShell 临时强制 CPU 测试（不改系统环境变量）：

```powershell
$env:SCSP_IMAGE_VIEWER_CPU = '1'
.\Run.bat
Remove-Item Env:SCSP_IMAGE_VIEWER_CPU
```

退出程序后再取消变量和重新运行。不要删除正常缓存或破坏游戏文件制造异常。

## 10. 导出结果、更新及故障排查

- **PASS**：本工具在本任务定义的校验范围内成功，不等于 Blender/Unity/MMD 任意场景下都能播放。
- **PARTIAL**：已完成部分输出，但存在配套缺项、歧义或转换失败。先查看报告和已保留的原文件。
- **FAIL**：任务未满足必要条件或运行失败，阅读对应报告，不将空目录视为完成。
- 大量资源可能耗费数GB磁盘空间。不要选择游戏 D 目录作为输出。已有输出不可随意覆盖；需要重新导出时检查新任务目录。
- 更新：保留 V0.7.5 已验收版及旧数据，另解压新版本。不要复制旧 .venv、native EXE 到新版本；重新准备依赖；索引和主数据需要同版本。
- 不要手动修改、删除共享 SQLite 缓存作为常规更新操作。需要诊断先备份，禁止清除游戏 D。设置路径为 %LOCALAPPDATA%\SCSP_Local_Resource_Extractor_V0_3_0\settings.json；共享索引缓存和缩略图位于 %LOCALAPPDATA%\SCSP_Local_Resource_Extractor_V0_2_2 下。
- 启动失败：运行 Diagnose.bat；检查 Python 64位、Tcl/Tk、项目 .venv 及包版本。setup/run/diagnostics 日志在 README 所列目录。
- FBX/场景/音频组件缺失：检查 [第三方依赖](THIRD_PARTY_zh-CN.md) 的版本、关键文件及相对路径，完整解压；不要下载不明 DLL 或单独从第三方 DLL 网站补文件。
- GPU 回退：检查 Build_Image_Viewer 输出、本机 C++ SDK、目标 EXE 版本；可正常使用 CPU，不应把 CPU 状态冒称硬件加速。
- 使用 [已知限制](KNOWN_LIMITATIONS_zh-CN.md) 与 [干净环境验收](CLEAN_ENVIRONMENT_CHECK_zh-CN.md) 判断是否属于已知情况。上传报告前脱敏并移除素材。

