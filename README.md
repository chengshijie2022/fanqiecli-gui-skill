# fanqiecli-gui Skill 安装说明

自包含技能：一键安装 `fanqie` CLI 并启动本地小说 GUI（真实搜索 / 相关度排序 / 全部分类标签检索与过滤 / 搜索历史 / 勾选下载 / 详情目录试读 / 整本并发下载 TXT）；深空星空暗色主题；windowed 打包，主程序与 CLI 子进程均不弹控制台黑框。

## 包内容

```
fanqiecli-gui/
├── SKILL.md                     # 技能入口（触发词与工作流）
├── manifest.json                # 版本 / 运行时 / CLI / 打包器清单
├── CHANGELOG.md                 # 版本变更记录
├── requirements.txt             # 源码模式 Python 依赖
├── scripts/
│   ├── install-cli.ps1          # CLI 安装 / 自检（SHA256 校验、写 PATH）
│   ├── setup-env.ps1            # Python 依赖准备 + FastAPI 兼容补丁
│   └── launch-gui.ps1           # 一键启动 GUI（优先 exe，回退源码）
├── assets/
│   ├── fanqiecli_gui.exe        # 预打包独立程序（Windows AMD64，免 Python）
│   ├── fanqiecli_gui.py         # GUI 源码
│   └── nebula.jpg               # 创生之柱风格深空星云背景（暗色主题）
└── references/
    ├── cli-usage.md             # CLI 命令速查
    ├── gui-usage.md             # GUI 操作说明
    └── architecture.md         # 分层架构与扩展点
```

## 安装方式

把整个 `fanqiecli-gui` 文件夹复制到任一技能根目录即可：

| 位置 | 用途 |
|---|---|
| `<项目>\.agents\skills\fanqiecli-gui\` | 项目级，仅当前项目生效 |
| `~/.claude/skills/`、`~/.codex/skills/`、`~/.cursor/skills/` 等 | 对应 Agent 全局 |
| 豆包用户技能目录（`.user_skills/`） | 本机全局 |

安装后**新开对话**，Agent 会自动发现技能；也可直接运行脚本启动：

```powershell
# 技能根目录下
pwsh scripts/launch-gui.ps1
```

## 运行前提

- **exe 模式（默认）**：Windows AMD64，无需 Python；windowed 无控制台窗口，首次启动约 5 秒自解压加载。
- **源码模式（回退）**：需 Python 3.10+，脚本自动安装 `flet==0.27.6` 并打兼容补丁。
- CLI 由 `install-cli.ps1` 自动下载官方二进制并校验；离线环境可预先把 `fanqie.exe` 放入 `%LOCALAPPDATA%\fanqie\bin`。

## 重新打包 exe（可选）

修改 `assets/fanqiecli_gui.py` 后，在项目目录用 PyInstaller 重打包：

```powershell
python -m PyInstaller --noconfirm --clean --windowed --onefile --name fanqiecli_gui `
  --add-data "assets/nebula.jpg;assets" `
  --collect-all flet --collect-all flet_web --collect-all fastapi --collect-all uvicorn `
  --collect-all starlette --hidden-import uvicorn.logging `
  --hidden-import uvicorn.protocols.http.h11_impl `
  --hidden-import uvicorn.protocols.websockets.websockets_impl `
  assets/fanqiecli_gui.py
```

产物放回 `assets/fanqiecli_gui.exe` 即可。
