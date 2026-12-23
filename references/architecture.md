# 架构说明 · fanqiecli-gui

本文件描述技能的分层结构、运行模型与扩展点，便于二次开发、排查问题与重新打包。

## 1. 目录结构

```
fanqiecli-gui/
├── manifest.json            # 版本/运行时/CLI/打包器清单（单一事实来源）
├── SKILL.md                 # 技能入口：触发词、工作流、功能一览
├── README.md                # 安装与分发说明
├── CHANGELOG.md             # 版本变更记录
├── requirements.txt         # 源码模式 Python 依赖（flet 锁定版本）
├── scripts/
│   ├── install-cli.ps1      # CLI 二进制安装/自检/校验/PATH
│   ├── setup-env.ps1         # 源码模式：定位 Python、装依赖、FastAPI 兼容补丁
│   └── launch-gui.ps1       # 一键启动：优先 exe，回退源码
├── assets/
│   ├── fanqiecli_gui.exe    # 预打包 windowed 独立程序（免 Python）
│   ├── fanqiecli_gui.py     # GUI 源码（可改、可二次打包）
│   └── nebula.jpg           # 深空星云背景（PyInstaller datas 打入 assets/）
└── references/
    ├── cli-usage.md          # CLI 命令速查与字段说明
    ├── gui-usage.md         # GUI 界面操作说明
    └── architecture.md       # 本文件
```

## 2. 源码分层（assets/fanqiecli_gui.py）

源码自下而上分为四层，上层可调用下层，下层不反向依赖表现层：

| 层 | 职责 | 关键对象 |
|---|---|---|
| ① 版本 / 设计令牌 / 常量 | 版本号、配色与圆角令牌、运行阈值、CLI 候选路径 | `APP_VERSION`、`C`、`RADIUS`、`SEARCH_PAGE_CAP` 等 |
| ② 领域模型（纯函数） | 书籍字段解析、标签体系、分词、相关性打分；不 import Flet，可独立单测 | `book_name/author/score/...`、`book_tag_list`、`tokenize`、`relevance` |
| ③ 基础设施 | fanqie 子进程封装：隐藏窗口、JSON 容错、流式下载回调 | `FanqieCLI`、`_proc_kwargs` |
| ④ 表现层 | Flet 控件构造器、状态字典、后台线程动作、布局组装 | `main()`、`_pill/_card/_score_chip/_empty_state` |

### 2.1 设计令牌

所有颜色、圆角集中在 `C` 与 `RADIUS` 两个常量中，控件构造器复用 `_pill / _card / _score_chip / _empty_state / _outline_pagination`，不在业务代码里散落硬编码色值。

### 2.2 领域函数约定

- 字段读取做了多别名兜底（书名 `original_book_name/book_name`、评分 `score/final_score_v3/final_score_v2` 等）。
- 标签汇总覆盖 `tags / pure_category_tags / category / complete_category / category_schema / category_v2`，字符串、JSON 数组、结构数组统一解析并去重；`_GENERIC_TAGS` 剔除「精品小说」等泛化质量标签。
- `relevance()` 返回 `(分数, 命中来源)`；书名精确 > 书名包含 > 作者 > 标签 > 简介/角色（弱信号）。弱信号只计分，不写入展示来源。

## 3. 状态模型

表现层所有可变状态集中在 `main()` 内的 `state` 字典：

| 键 | 含义 |
|---|---|
| `books_all` | 搜索拉取并去重后的全量书籍（原始顺序） |
| `books` | 当前页可见书籍 |
| `book` / `sel_book` | 当前展开书籍；`sel_book` 用于列表行高亮 |
| `chapters_all` / `chapters` / `_sel` | 全量目录、当前页目录、选中章节索引 |
| `checked` | 勾选下载的 book_id 集合 |
| `spage` / `cpage` | 书籍 / 目录分页 |
| `busy` | 下载互斥锁，避免并发下载互相覆盖 |
| `tokens` | 上次搜索分词，用于相关度排序 |
| `categories` | 本次结果聚合出的标签下拉项 |
| `history` | 本地搜索历史（`fq_cache/search_history.json`） |

排序/过滤只在内存中重排 `books_all`，不删减 CLI 返回的任何结果；「原始结果」排序保留 CLI 顺序不重排。

## 4. 线程模型

- 所有 CLI 调用放在守护线程（`threading.Thread(daemon=True)`）中执行，界面主线程不阻塞。
- 线程内通过回调更新控件（`add_log` / `set_status` / `render_books` 等），最后统一 `page.update()`。
- `busy` 标志在单本与批量下载入口互斥；批量下载按勾选顺序串行下载，单本内部仍由 CLI 的 `-w` 并发抓取章节。

## 5. 子进程与无窗口约定

- Windows 下以 `CREATE_NO_WINDOW (0x08000000)` + `STARTUPINFO/SW_HIDE` 双重抑制子进程黑框（`_proc_kwargs()`）。
- 打包为 windowed 后 `sys.stdout/stderr` 可能被剥离，启动时先兜底为空设备，避免 uvicorn/flet 写日志阻塞。
- JSON 输出做了容错：直接解析失败时截取首个 `[`/`{` 到末尾 `]`/`}` 再解析。

## 6. 扩展点

- **新增排序方式**：在 `_sorted()` 增加分支，并在 `sort_dropdown.options` 补选项。
- **新增标签字段**：在 `book_tag_list()` 的字段循环里追加键名。
- **新增结果列**：在 `book_table.columns` 与 `_book_row()` 单元格成对补充。
- **调整视觉**：只改 `C / RADIUS` 与构造器，不动领域逻辑。
- **新增 CLI 子命令**：在 `FanqieCLI` 增加方法，表现层通过线程调用。

## 7. 重新打包

1. 改 `assets/fanqiecli_gui.py`；
2. 清理残留进程后用 PyInstaller 重打包（onefile + windowed，收集 flet/flet_web/fastapi/uvicorn/starlette；`--add-data "assets/nebula.jpg;assets"` 把星云背景打入临时目录，冻结态从 `sys._MEIPASS/assets/nebula.jpg` 读取，缺失回退渐变）；
3. 产物覆盖 `assets/fanqiecli_gui.exe`；
4. 同步源码与 exe 到各安装副本，校验哈希一致，重建分发包。

详细命令见 `README.md`「重新打包 exe」一节。

## 8. 边界

- 仅监听本机回环地址，不做内网穿透 / 公网隧道。
- `fanqie` 为第三方工具，仅用于获取用户有权访问的公开内容，遵守平台条款与版权要求。
