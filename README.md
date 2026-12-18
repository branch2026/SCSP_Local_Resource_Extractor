# SCSP Local Resource Extractor

THE IDOLM@STER SHINY COLORS Song for Prism Local Resource Extractor

偶像大师 闪耀色彩 Song for Prism 本地资源提取工具

## 项目简介

SCSP Local Resource Extractor 是面向《アイドルマスター シャイニーカラーズ Song for Prism》的本地资源浏览与提取工具。

通过资源索引和主数据关联游戏本地缓存，提供人物与装扮_模型、动作、场景、歌曲、音频及图片等资源的浏览、预览、转换及导出。

项目采用 Python、Tkinter 和 SQLite 开发，结合 C#、.NET 9 实现音频试听，使用 C++ 与 Direct2D 实现图片硬件加速，并集成 Unity 资源解析及第三方转换工具，实现原始资源的提取及格式转换，支持 FBX、Unity 工程、.anim、JSON、WAV、PNG 等格式导出。

## 功能特性

- **资源检索及导出**：关键词搜索、分类筛选、排序，原始资源提取、转换及批量导出。
- **人物与装扮**：角色、服装、发型、饰品及套装浏览，自定义人物搭配、模型变体选择，人物部件 FBX 及贴图导出。可使用[scsp_mmd_tools](https://github.com/patchouliwxy/scsp_mmd_tools)转换PMX。
- **人物模型库**：原始人物 Prefab 查询及提取。
- **场景库**：Unity 场景工程或静态场景 FBX 及贴图导出。
- **动作库**：动作资源导出，支持 `.anim`、身体动作与根位移合并 及 口型 JSON。
- **歌曲动作**：关联官方歌曲名称及封面，支持指定站位、身体动作与根位移合并、表情、口型、相机及配套资源的组合导出，可使用[scsp_mmd_tools](https://github.com/patchouliwxy/scsp_mmd_tools)转换VMD。
- **音频库**：支持偶像演唱歌曲、伴奏、BGM、SHINY RUNWAY、剧情对白、音效等音频分类，关联官方歌曲名称及原版封面，支持多音轨试听、播放进度调节、音量调节、单曲循环、指定音轨及批量 WAV 导出。
- **图片 / 贴图**：提供 22 种资源细分分类，支持原始分辨率 PNG 导出、Alpha 透明通道保留，以及单张和批量导出。
- **图片查看器**：双击查看原图、连续缩放、拖动、前后翻页、相邻图片后台预读及可选 Direct2D 硬件加速。
- **性能优化**：SQLite 索引缓存、虚拟化资源列表及缩略图缓存。

## 运行环境

| 项目 | 要求 |
| --- | --- |
| 操作系统 | Windows 10 x64、 Windows 11 x64（实机验收环境：Win10_22H2）|
| Python | [Python 3.10+ x64](https://www.python.org/downloads/windows/)，需包含 Tcl/Tk、pip、venv；已测试 3.14.10 |
| 游戏资源 | SCSP DMM 版已下载至本地的游戏资源文件 |
| 资源索引 | [SCSP Resource Indexer](https://github.com/branch2026/SCSP_Resource_Indexer) 生成的资源索引 JSON |
| 主数据 | [SCSP Master Data Extractor](https://github.com/branch2026/SCSP_Master_Data_Extractor) 的完整主数据输出目录，已验证 V0.3.4-dev |
| 音频试听（可选） | [.NET 9 SDK x64](https://dotnet.microsoft.com/download/dotnet/9.0) 用于构建试听播放器，.NET 9 Desktop Runtime x64 用于运行 |
| 图片查看器硬件加速（可选） | Visual Studio 2022 C++ x64 工具链及 Windows SDK，用于构建 Direct2D 查看器。Visual Studio 不是主程序的必需依赖。未构建 Direct2D 组件或硬件加速不可用时，程序使用 CPU 查看器。 |
| 转换组件 | AssetStudioMod CLI 0.19.0.0、AssetRipper 2.0.0、vgmstream r2117 及配套依赖 |


## 使用方法

### 1. 获取项目

从 GitHub Releases 获取发行包并完整解压至可写目录，建议使用全英文路径

### 2. 准备资源索引与主数据

使用 [SCSP Resource Indexer](https://github.com/branch2026/SCSP_Resource_Indexer) 获取 scsp-index.json，用于资源检索、分类、文件定位、依赖关系关联及原始资源提取与转换。

使用 [SCSP Master Data Extractor](https://github.com/branch2026/SCSP_Master_Data_Extractor) 提取对应版本的主数据，用于角色资料、官方名称、服装、发型、饰品、套装、模型及歌曲名称关联，并保留完整的主数据输出目录。

资源索引、主数据与本地游戏资源版本应保持一致。

### 3. 安装并启动

首次使用时，在程序目录中依次双击：

- `Setup_Optional_Dependencies.bat`：创建 Python 虚拟环境并安装项目依赖。
- `Build_Listen_Player.bat`：构建内置音频试听播放器。
- `Run.bat`：启动程序，并自动尝试构建 Direct2D 硬件加速图片查看器。

首次启动后，导入资源索引文件及完整的主数据目录，
确认本地游戏缓存目录并设置资源导出目录。

完成初始化后，后续使用只需双击 `Run.bat`。

### 4. 导入本地资源

DMM 版默认资源缓存目录：

```text
%USERPROFILE%\AppData\LocalLow\BNE\imasscprism\D
```

1. 点击「导入资源索引」，选择对应版本的索引文件。
2. 点击「导入主数据目录」，选择完整主数据输出文件夹。
3. 设置「本地缓存目录」，选择实际游戏 `D` 文件夹。
4. 设置「导出目录」，自定义导出文件的保存位置。

每次启动后需手动导入资源索引及主数据。索引、主数据和缓存应相互对应。

### 5. 资源浏览与导出

| 操作 | 说明 |
| --- | --- |
| 单击资源卡片 | 查看资源信息及可用预览 |
| 勾选多项资源 | 进行批量导出 |
| 导出当前 / 已选人物部件 FBX | 导出人物服装、发型、饰品、套装部件 |
| 导出当前搭配 FBX | 将所需部件加入当前搭配，可自定义选择模型变体后导出 |
| 导出当前 / 已选场景 | 选择 Unity 工程或静态 FBX |
| 导出当前 / 已选动作 anim | 导出 anim，符合规则时可合并根位移 |
| 导出当前口型 JSON | 提取可识别的口型数据 |
| 试听当前音频 | 选择音轨，播放、暂停、调节进度及音量 |
| 导出当前 / 已选音频 WAV | 单项或批量导出音频 |
| 导出当前音轨 WAV | 仅导出当前试听窗口中选择的音轨 |
| 双击图片_打开内置图片查看器 | 查看原图；滚轮缩放、拖动查看局部，左右方向键或箭头翻页 |
| 导出当前 / 已选图片 PNG | 导出原图，保留原始尺寸及 Alpha 通道 |
| 导出当前资源 / 导出已选 | 提取原始及解码资源 |

### 6. 歌曲动作与 VMD

1. 在「歌曲动作」中选择歌曲，如 `032_kjunbl`、`123_kaitov`。
2. 点击歌曲动作专用导出按钮，选择所需站位及根位移、表情、口型、相机等配套项目。
3. 保留导出的完整 `song-job-时间戳` 文件夹。
4. 可使用[scsp_mmd_tools](https://github.com/patchouliwxy/scsp_mmd_tools) 检查歌曲任务并转换 VMD。
5. 在 MMD 中分别加载人物动作和相机 VMD。

## 技术架构

| 组件 | 用途 |
| --- | --- |
| Python / Tkinter | 桌面主界面及导出任务处理 |
| SQLite | 资源索引持久化与查询 |
| [UnityPy](https://github.com/K0lb3/UnityPy) / [Pillow](https://github.com/python-pillow/Pillow) | Unity 资源解析与图片处理 |
| [AssetStudioMod](https://github.com/aelurum/AssetStudioMod) CLI 0.19.0.0 | 模型及静态场景 FBX 导出 |
| [AssetRipper](https://github.com/AssetRipper/AssetRipper) 2.0.0 | Unity 工程及动画恢复 |
| [vgmstream](https://github.com/vgmstream/vgmstream) r2117 | 音频解码 |
| C# / .NET 9 / [NAudio](https://github.com/naudio/NAudio) | 音频试听 |
| C++ / Direct2D | 图片查看器硬件加速 |

### 主要版本记录

| 版本 | 更新内容 |
| --- | --- |
| V0.3.x | 人物与装扮、模型关联及自定义搭配 |
| V0.4.x | 场景库与场景导出 |
| V0.5.x | 动作导出、根位移与口型处理 |
| V0.6.x | 音频库、试听、指定音轨、歌曲封面与名称关联 |
| V0.7.1 | 歌曲动作组合导出与外部 VMD 转换兼容 |
| V0.7.2 | PNG 导出修复 |
| V0.7.3 | 图片 / 贴图细分分类 |
| V0.7.4 | 独立图片查看器、连续缩放优化及硬件加速 |
| V0.7.5 | 相邻图片预读、翻页性能优化 |

当前发行版本：**V0.7.5 RC2**。

## 已知限制

- 原始资源必须具备所需的实际缓存和配套数据；缺项及不支持的资源格式可能影响导出。
- 人物按部件导出 FBX，暂无完整人物自动组装、PMX 转换及 3D 预览功能。
- 静态场景 FBX 不包含全部动态演出效果，Unity 工程需按实际资源版本适配。
- 歌曲动作 VMD 转换依赖[scsp_mmd_tools](https://github.com/patchouliwxy/scsp_mmd_tools)及完整动作配套；部分歌曲可能无法转换。歌曲角色筛选、成员站位以及剧情 Cue 角色关联暂未完善。
- 图片分类基于资源命名规则。Direct2D 已在 Windows 10 + RTX 30X0 上实机验证，其他显卡及 Windows 11 尚未全面测试。
- 部分功能依赖第三方转换组件，其他 Windows 环境的兼容性仍有待验证。

## 文件与隐私

程序只读访问原始游戏缓存，导出文件保存于用户选择的目录。遇到异常时可运行 `Diagnose.bat` 并查看导出任务报告及日志：

```text
%LOCALAPPDATA%\SCSP_Local_Resource_Extractor_V0_3_0\logs
```

更详细的使用教程、已知限制与依赖说明见发行包 `docs/` 目录中的相关文档。提交 Issue 或共享日志前，请移除个人信息。

## 参考项目与致谢

感谢以下项目及其开发者：

- [SCSP-Resource-Downloader — patchouliwxy](https://github.com/patchouliwxy/SCSP-Resource-Downloader)：参考其资源分类体系、原版缩略图展示、卡片式资源浏览及资源关联设计；选择性复用和改造其模型处理、贴图处理及 FBX 导出等成熟实现。
- [Tenkabana](https://github.com/misaki1301/Tenkabana)：本地缓存结构参考。
- AssetStudioMod、AssetRipper、UnityPy、Pillow、vgmstream、NAudio：相关开源工具及技术。

## License

本项目源码依据 [GNU General Public License v3.0 (GPL-3.0)](https://www.gnu.org/licenses/gpl-3.0.html) 发布，第三方组件及复用代码遵循各自许可证与版权声明。

本项目为非官方工具，游戏及相关素材的权利归相应权利人所有，请在有权使用的范围内进行研究与个人学习。
