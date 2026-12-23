# CLI 命令速查（fanqie 1.3.2）

独立单文件二进制，无需 Python / 账号 Cookie；直出 UTF-8 明文，支持 `--json` 结构化输出与 `./fq_cache` 章节级断点续传。

## 前置检查

```powershell
fanqie --version     # 应输出 fanqie 1.3.2
fanqie --help        # 全部子命令
```

未安装时运行技能脚本：`pwsh scripts/install-cli.ps1`（下载 → 校验 SHA256 → 写入用户 PATH）。

## 常用命令

| 目的 | 命令 |
|---|---|
| 搜书 | `fanqie search "关键词" --pages 2 --json` |
| 交互选书直接下载 | `fanqie search "关键词" --pick` |
| 书籍详情 | `fanqie info <book_id> --json` |
| 目录（前 N 章） | `fanqie chapters <book_id> --limit 30 --json` |
| 全量目录 | `fanqie chapters <book_id> --all --json` |
| 单章正文 | `fanqie chapter <item_id> --limit 1500` |
| 整本下载 | `fanqie download <book_id>` |
| 区间下载 | `fanqie download <book_id> --start 1 --end 50 -w 16 -o out.txt` |
| 统计开关 | `fanqie telemetry status / on / off` |

## 参数约定

- `book_id`：来自搜索 / 详情结果；`item_id`：来自目录列表。
- 章节号 **1-based，含端点**（`--start 1 --end 5` 即第 1~5 章）。
- 下载：`-w/--workers` 并发（推荐 8~24）；`--cache DIR` 缓存目录（默认 `./fq_cache`）；`-o/--output` 省略时自动按书名命名。
- 脚本 / Agent 解析务必带 `--json`，不要用正则抠终端表格文本。

## 搜索结果关键字段

| 字段 | 说明 |
|---|---|
| `book_id` | 书籍 ID，后续详情 / 目录 / 下载都用它 |
| `original_book_name` / `book_name` | 书名 |
| `author` / `original_author` | 作者 |
| `score` / `final_score_v3` | 评分（字符串，如 `9.9`） |
| `word_number` | 字数（字符串，单位：字；`0` 表示缺失） |
| `serial_count` / `chapter_number` | 章节数（字数缺失时可作篇幅参考） |
| `read_count` / `reader_uv_14day` | 在读热度（用于热度排序） |
| `category` / `pure_category_tags` / `tags` | 分类与标签 |
| `abstract` / `book_abstract_v2` | 简介 |
| `roles` / `role` | 主要角色 |

## 缓存与续传

- 成功章节按 `book_id` / `item_id` 写入 `./fq_cache`；中断后用相同命令重跑，已下载章节本地命中，只补缺失部分。
- 下载长篇整本前，先告知用户大致章节数与保存目录。

## 示例流程（《十日终焉》book_id `7143038691944959011`）

```powershell
fanqie search "十日终焉" --json
fanqie info 7143038691944959011 --json
fanqie chapters 7143038691944959011 --all --json
fanqie chapter <item_id> --limit 500
fanqie download 7143038691944959011 -w 24 --cache ./fq_cache
```
