---
name: fanqiecli-gui
description: 番茄小说 CLI 与图形界面一体化技能。一键安装 fanqie 命令行并启动本地 GUI：搜书、按书名/评分/字数排序、勾选批量下载、点击查看详情与章节目录、单章试读、整本并发下载 TXT。当用户要求搜索/下载番茄小说、打开小说阅读器界面、整理书单或按评分字数排序小说时触发。
---

# fanqiecli-gui · 番茄小说 CLI + 本地 GUI

基于官方 `fanqie` 单文件命令行（v1.3.2）封装的一体化技能：脚本自动完成 CLI 安装自检，GUI 提供搜书、排序、勾选下载、详情/目录/试读与整本并发下载；后台线程调用 CLI，界面不卡顿，章节级缓存断点续传。

## 目录结构

```
fanqiecli-gui/
├── SKILL.md                     # 本文件（技能入口）
├── requirements.txt             # 源码模式 Python 依赖（flet 0.27.6）
├── scripts/
│   ├── install-cli.ps1          # 安装/自检 fanqie 二进制（校验 SHA256、写入用户 PATH）
│   ├── setup-env.ps1            # 源码模式：定位 Python、装依赖、打 FastAPI 兼容补丁
│   └── launch-gui.ps1           # 一键启动：优先 exe，回退源码
├── assets/
│   ├── fanqiecli_gui.exe        # 预打包独立程序（免 Python，Windows AMD64）
│   └── fanqiecli_gui.py         # GUI 源码（可改可二次打包）
└── references/
    ├── cli-usage.md             # CLI 命令速查与脚本化用法
    └── gui-usage.md             # GUI 界面操作说明
```

## 标准工作流（Agent 操作步骤）

### 1. 启动 GUI（用户想打开界面 / 下载小说时）

在本技能根目录执行启动脚本，它会先自检并按需安装 CLI，再优先启动自带 exe：

```powershell
pwsh scripts/launch-gui.ps1
```

- 启动后弹出控制台窗口（显示本地随机端口），浏览器自动打开界面；
- 自带 exe 缺失时，脚本自动检查 Python 与 flet 依赖，必要时运行 `setup-env.ps1` 后以源码启动；
- 下载的 TXT 与缓存 `./fq_cache` 落在启动时所在目录。

### 2. 直接调用 CLI（对话式查书 / 取正文时）

先确认二进制可用：

```powershell
fanqie --version
```

缺失时运行 `pwsh scripts/install-cli.ps1` 安装。常用命令与字段说明见 `references/cli-usage.md`，界面功能见 `references/gui-usage.md`。

## GUI 功能一览

- **搜书**：关键词拉取全部可获取结果并去重（页数上限 50，无更多结果自动停止），每页 10 本翻页，标签显示总数。
- **排序**：综合 / 书名 / 评分 / 字数，评分与字数降序、书名升序。
- **勾选下载**：行内复选框单选，表头全选；每行右侧「下载」单行下载；底部「批量下载选中（N）」打包下载。
- **点击直显**：点选书籍即右侧自动加载详情与目录；目录分页（每页 100 章），选中章节可试读。
- **下载**：整本下载，固定最大并发 24，TXT 自动按书名命名，缓存续传。

## 边界与约定

- 不做内网穿透 / 公网隧道；GUI 仅监听本机回环地址。
- 下载长篇整本前，先告知用户大致章节数与输出目录；试读优先用 CLI 单章读取。
- `fanqie` 为第三方工具，仅用于获取用户有权访问的公开内容；遵守平台条款与版权要求。
- 源码模式若报 `FastAPI.__init__() got an unexpected keyword argument 'openapi_prefix'`，`setup-env.ps1` 会自动修补；重建 Python 环境后重跑一次即可。
