---
name: fanqiecli-gui
description: 番茄小说 CLI 与图形界面一体化技能。一键安装 fanqie 命令行并启动本地 GUI：真实搜索（分词、相关性打分、全部分类标签检索与过滤、搜索历史，保留 CLI 全量结果）、按相关度优先/原始结果/书名/评分/字数/热度排序、勾选批量下载、点击查看详情与章节目录、单章试读、整本并发下载 TXT；无控制台窗口运行，子进程不弹窗。当用户要求搜索/下载番茄小说、打开小说阅读器界面、整理书单或按评分字数排序小说时触发。
---

# fanqiecli-gui · 番茄小说 CLI + 本地 GUI

基于官方 `fanqie` 单文件命令行（v1.3.2）封装的一体化技能：脚本自动完成 CLI 安装自检，GUI 提供智能搜书、多维排序、分类过滤、搜索历史、勾选下载、详情/目录/试读与整本并发下载；后台线程调用 CLI，界面不卡顿，章节级缓存断点续传；windowed 打包，运行时不弹控制台黑框。

## 目录结构

```
fanqiecli-gui/
├── SKILL.md                     # 本文件（技能入口）
├── manifest.json                # 版本 / 运行时 / CLI / 打包器清单（单一事实来源）
├── CHANGELOG.md                 # 版本变更记录
├── requirements.txt             # 源码模式 Python 依赖（flet 0.27.6）
├── scripts/
│   ├── install-cli.ps1          # 安装/自检 fanqie 二进制（校验 SHA256、写入用户 PATH）
│   ├── setup-env.ps1            # 源码模式：定位 Python、装依赖、打 FastAPI 兼容补丁
│   └── launch-gui.ps1           # 一键启动：优先 exe，回退源码
├── assets/
│   ├── fanqiecli_gui.exe        # 预打包独立程序（免 Python，Windows AMD64）
│   ├── fanqiecli_gui.py         # GUI 源码（可改可二次打包）
│   └── nebula.jpg               # 深空星云背景（暗色主题资源）
└── references/
    ├── cli-usage.md             # CLI 命令速查与脚本化用法
    ├── gui-usage.md             # GUI 界面操作说明
    └── architecture.md          # 分层、状态/线程模型、扩展点与打包流程
```

## 标准工作流（Agent 操作步骤）

### 1. 启动 GUI（用户想打开界面 / 下载小说时）

在本技能根目录执行启动脚本，它会先自检并按需安装 CLI，再优先启动自带 exe：

```powershell
pwsh scripts/launch-gui.ps1
```

- 启动后不弹控制台窗口，浏览器自动打开界面；
- 自带 exe 缺失时，脚本自动检查 Python 与 flet 依赖，必要时运行 `setup-env.ps1` 后以源码启动；
- 下载的 TXT 与缓存 `./fq_cache` 落在技能根目录。

### 2. 直接调用 CLI（对话式查书 / 取正文时）

先确认二进制可用：

```powershell
fanqie --version
```

缺失时运行 `pwsh scripts/install-cli.ps1` 安装。常用命令与字段说明见 `references/cli-usage.md`，界面功能见 `references/gui-usage.md`。

## GUI 功能一览

- **智能搜索**：关键词自动分词（空格/顿号/逗号/冒号分隔，去停用词、去重）；相关性打分按 书名精确 > 书名包含 > 作者 > 全部分类标签 > 简介/角色（弱信号）加权，并叠加评分、热度、篇幅与关键词覆盖度；书名旁只标注强命中来源（书名/作者/标签），弱信号不打标。
- **全量结果**：拉取全部可获取结果并去重（页数上限 50，无更多结果自动停止），每页 10 本翻页，标签显示总数与耗时。
- **排序**：相关度优先（关键词命中→评分→热度微调）/ 原始结果（保留 CLI 返回顺序，不重排）/ 书名 / 评分 / 字数 / 热度，切换即重排当前结果，不重复拉取；任何排序都不删减 CLI 搜索到的结果。
- **标签过滤**：汇总本次结果的全部分类标签（`tags` / `pure_category_tags` / `category` / `category_schema` / `category_v2`，剔除泛化质量标签），下拉二次筛选；表头全选作用于筛选后的结果。
- **搜索历史**：最近 10 条关键词本地持久化（`./fq_cache/search_history.json`），点击即重搜，可一键清空。
- **勾选下载**：行内复选框单选，表头全选；每行右侧「下载」单行下载；底部「批量下载选中（N）」打包下载。
- **点击直显**：点选书籍即右侧自动加载详情与目录；目录分页（每页 100 章），选中章节可试读。
- **下载**：整本下载，固定最大并发 24，TXT 自动按书名命名，缓存续传。
- **无窗口运行**：exe 为 windowed 打包，stdout/stderr 自动兜底；详情/目录/正文/下载触发的 CLI 子进程均以 `CREATE_NO_WINDOW` 隐藏启动，后台服务 + 浏览器界面，不产生任何控制台黑框。
- **深空暗色主题**：创生之柱风格星云背景铺满窗口，上覆深色蒙版；卡片、输入框、表格、Markdown、正文与日志终端统一暗色适配；背景图缺失时回退深空渐变。

## 边界与约定

- 不做内网穿透 / 公网隧道；GUI 仅监听本机回环地址。
- 下载长篇整本前，先告知用户大致章节数与输出目录；试读优先用 CLI 单章读取。
- `fanqie` 为第三方工具，仅用于获取用户有权访问的公开内容；遵守平台条款与版权要求。
- 源码模式若报 `FastAPI.__init__() got an unexpected keyword argument 'openapi_prefix'`，`setup-env.ps1` 会自动修补；重建 Python 环境后重跑一次即可。
