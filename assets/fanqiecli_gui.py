# -*- coding: utf-8 -*-
"""
fanqiecli GUI —— 番茄小说 CLI 图形界面（Flet 版）v2.0
=====================================================
基于本机已安装的 `fanqie` 单文件二进制，用 Flet 封装：

搜索体系（智能搜索）
  - 关键词智能分词：空格 / 顿号 / 逗号 / 斜杠等分隔，自动去重、归一化
  - 相关性打分：书名精确 > 书名包含 > 作者 > 全部分类标签 > 简介/角色（弱信号），再叠加评分、热度、篇幅加权
  - 相关度优先排序（默认），另支持原始结果 / 书名 / 评分 / 字数 / 热度排序
  - 分类标签二次过滤（汇总 tags / pure_category_tags / category / category_schema / category_v2）；搜索历史（本地持久化，点击即重搜）；书名旁仅展示强命中来源；耗时统计
  - 拉取全部可获取结果并去重，每页 10 本翻页

其他功能
  - 勾选（单选 / 全选）+ 行内下载按钮，批量下载勾选结果
  - 点击书籍即右侧直显详情与章节目录，目录分页、单章正文试读
  - 整本下载，固定最大并发；后台线程执行 CLI，界面不卡死；缓存续传由 CLI 负责
  - 无控制台窗口运行（打包为 windowed，stdout/stderr 自动兜底到空设备）

依赖：flet 0.27.x；运行前提是本机已装好 fanqie 二进制。
"""

import os
import sys
import json
import re
import shutil
import subprocess
import threading
import time
import math
from pathlib import Path

# ---------------------------------------------------------------------------
# 0. 无窗口兜底：windowed 打包后 sys.stdout/stderr 可能被剥离，先替换为空设备，
#    避免 uvicorn / flet 写日志时因句柄缺失阻塞或报错。
# ---------------------------------------------------------------------------

def _null_stream():
    return open(os.devnull, "w", encoding="utf-8", errors="replace")


if getattr(sys, "stdout", None) is None or not hasattr(sys.stdout, "write"):
    sys.stdout = _null_stream()
if getattr(sys, "stderr", None) is None or not hasattr(sys.stderr, "write"):
    sys.stderr = _null_stream()

import flet as ft  # noqa: E402

# ---------------------------------------------------------------------------
# 1. 常量与 CLI 调用封装
# ---------------------------------------------------------------------------

CANDIDATE_BINS = [
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "fanqie", "bin", "fanqie.exe"),
    os.path.expanduser("~/.local/bin/fanqie"),
    shutil.which("fanqie") or "",
]

SEARCH_PAGE_CAP = 50     # 结果拉取页数上限；CLI 在无更多结果时自动停止
SEARCH_WORKERS = 8       # 搜索翻页内部并发
MAX_WORKERS = 24         # 整本下载最大并发
BOOK_PAGE_SIZE = 10      # 搜索结果每页条数
CHAP_PAGE_SIZE = 100     # 目录每页条数
HISTORY_MAX = 10         # 本地搜索历史条数


def resolve_cli() -> str:
    for p in CANDIDATE_BINS:
        if p and os.path.exists(p):
            return p
    return shutil.which("fanqie") or ""


def _to_int(s):
    s = str(s or "").strip()
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def book_name(b: dict) -> str:
    return b.get("original_book_name") or b.get("book_name") or "未知"


def book_author(b: dict) -> str:
    return b.get("original_author") or b.get("author") or "—"


def book_score(b: dict) -> float:
    for k in ("score", "final_score_v3", "final_score_v2"):
        try:
            return float(b.get(k) or 0)
        except (TypeError, ValueError):
            continue
    return 0.0


def book_chapters(b: dict) -> int:
    return _to_int(b.get("serial_count") or b.get("chapter_number")) or 0


def book_words(b: dict) -> int:
    return _to_int(b.get("word_number")) or 0


def book_read_count(b: dict) -> int:
    return _to_int(b.get("read_count") or b.get("reader_uv_14day") or 0) or 0


def _coerce_tag_list(raw) -> list[str]:
    """把字符串 / JSON 数组 / 结构数组字段解析成去重标签列表。"""
    if not raw:
        return []
    if isinstance(raw, list):
        items = raw
    else:
        s = str(raw).strip()
        if not s:
            return []
        if s.startswith("["):
            try:
                items = json.loads(s)
            except json.JSONDecodeError:
                items = [x for x in re.split(r"[,，、/|]", s) if x]
        else:
            items = [x for x in re.split(r"[,，、/|]", s) if x]
    out = []
    for it in items:
        if isinstance(it, dict):
            name = it.get("name") or it.get("Name") or it.get("category") or ""
            if name:
                out.append(str(name))
        elif it:
            out.append(str(it))
    seen, res = set(), []
    for x in out:
        x = x.strip()
        if x and x not in seen:
            seen.add(x)
            res.append(x)
    return res


def book_tag_list(b: dict) -> list[str]:
    """汇总书籍全部分类标签：标签串 + 分类串 + 结构数组（category_schema / category_v2）。"""
    tags: list[str] = []
    for k in ("tags", "pure_category_tags", "category", "complete_category"):
        tags += _coerce_tag_list(b.get(k))
    for k in ("category_schema", "category_v2"):
        tags += _coerce_tag_list(b.get(k))
    seen, res = set(), []
    for x in tags:
        if x in _GENERIC_TAGS:
            continue
        if x not in seen:
            seen.add(x)
            res.append(x)
    return res


def book_category(b: dict) -> str:
    lst = book_tag_list(b)
    return lst[0] if lst else "未分类"


def book_tags(b: dict) -> str:
    return ", ".join(book_tag_list(b))


def book_abstract(b: dict) -> str:
    return b.get("abstract") or b.get("book_abstract_v2") or ""


def fmt_words(w) -> str:
    n = _to_int(w) or 0
    if n <= 0:
        return "—"
    if n >= 10000:
        return f"{n / 10000:.1f}万"
    return str(n)


def fmt_read(n: int) -> str:
    if n <= 0:
        return "—"
    if n >= 10000:
        return f"{n / 10000:.1f}万"
    return str(n)


# Windows 下隐藏子进程控制台：父程序为 windowed 时，子进程默认会另弹黑框，
# 必须用 CREATE_NO_WINDOW + 隐藏窗口 STARTUPINFO 双重抑制。
if os.name == "nt":
    _CREATE_NO_WINDOW = 0x08000000
    _HIDE_STARTUPINFO = subprocess.STARTUPINFO()
    _HIDE_STARTUPINFO.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    _HIDE_STARTUPINFO.wShowWindow = 0  # SW_HIDE


def _proc_kwargs() -> dict:
    if os.name == "nt":
        return {"creationflags": _CREATE_NO_WINDOW, "startupinfo": _HIDE_STARTUPINFO}
    return {}


# ---------------------------------------------------------------------------
# 2. 智能搜索：分词 / 相关性打分 / 过滤排序
# ---------------------------------------------------------------------------

_TOKEN_SPLIT = re.compile(r"[\s,，、;；/|·:：]+")
_STOPWORDS = {"作者", "小说", "书", "的", "全集", "最新", "全文", "阅读", "下载", "txt"}
_STRONG_REASONS = {"书名精确", "书名", "作者", "标签"}
_GENERIC_TAGS = {"精品小说", "小说", "全本", "完结", "免费", "首发", "男频", "女频"}


def tokenize(query: str) -> list[str]:
    """分词：分隔符切分、小写归一、去停用词、去重保序。"""
    tokens, seen = [], set()
    for raw in _TOKEN_SPLIT.split((query or "").lower()):
        t = raw.strip("\"'“”‘’()（）[]【】")
        if t and t not in _STOPWORDS and t not in seen:
            seen.add(t)
            tokens.append(t)
    return tokens


def _hit(text: str, token: str) -> bool:
    return token in (text or "").lower()


def relevance(b: dict, tokens: list[str]) -> tuple[float, list[str]]:
    """返回 (相关性分数, 命中来源标签)。"""
    if not tokens:
        return 50.0, []

    name = book_name(b).lower()
    author = book_author(b).lower()
    tag_list = [t.lower() for t in book_tag_list(b)]
    tags_text = " ".join(tag_list)
    abstract = book_abstract(b).lower()
    roles = str(b.get("roles") or b.get("role") or "").lower()

    score = 0.0
    reasons: list[str] = []
    hit_tokens: set[str] = set()

    # 书名命中（权重最高）
    if any(t == name for t in tokens) or name == "".join(tokens):
        score += 120
        reasons.append("书名精确")
        hit_tokens.update(tokens)
    else:
        name_hits = [t for t in tokens if t in name]
        if name_hits:
            score += 30 + 12 * len(name_hits)
            reasons.append("书名")
            hit_tokens.update(name_hits)

    # 作者命中
    author_hits = [t for t in tokens if t in author]
    if author_hits:
        score += 45 + 10 * len(author_hits)
        reasons.append("作者")
        hit_tokens.update(author_hits)

    # 标签 / 分类命中（标签词与关键词双向包含，覆盖分类体系里的全部标签）
    tag_hits = [
        t for t in tokens
        if any(t in tag or tag in t for tag in tag_list) or t in tags_text
    ]
    if tag_hits:
        score += 18 + 4 * len(tag_hits)
        reasons.append("标签")
        hit_tokens.update(tag_hits)

    # 简介 / 角色命中（弱信号，仅计入分数，不在书名旁展示）
    if any(t in abstract for t in tokens):
        score += 6
    if any(t in roles for t in tokens):
        score += 6

    # 覆盖度：命中关键词占比越高，分越稳
    coverage = len(hit_tokens) / len(tokens)
    score *= 0.6 + 0.4 * coverage

    # 评分 / 热度 / 篇幅仅作同档微弱加权，不能压过关键词本身的命中
    score += min(book_score(b), 10.0) * 0.3
    score += min(math.log10(book_read_count(b) + 1) * 1.5, 4.0)
    score += min(book_chapters(b) / 100.0, 2.0)

    # 多词未在书名/作者/标签中命中任何一个，降权（仅简介弱相关）
    if not reasons:
        score *= 0.4

    return round(score, 2), reasons


class FanqieCLI:
    """子进程调用 fanqie 二进制，结构化返回 JSON / 文本。"""

    def __init__(self, bin_path: str):
        self.bin = bin_path

    def _run(self, args: list[str], timeout: int = 120) -> tuple[int, str, str]:
        proc = subprocess.run(
            [self.bin] + args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            **_proc_kwargs(),
        )
        return proc.returncode, proc.stdout, proc.stderr

    @staticmethod
    def _parse_json(text: str):
        text = (text or "").strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            starts = [i for i in (text.find("["), text.find("{")) if i >= 0]
            if starts:
                start = min(starts)
                end = max(text.rfind("]"), text.rfind("}"))
                if end > start:
                    try:
                        return json.loads(text[start : end + 1])
                    except json.JSONDecodeError:
                        return None
            return None

    def search(self, keyword: str, pages: int = SEARCH_PAGE_CAP) -> list[dict]:
        _, out, _ = self._run(
            ["search", keyword, "--pages", str(pages), "-w", str(SEARCH_WORKERS), "--json"]
        )
        data = self._parse_json(out)
        return data if isinstance(data, list) else []

    def info(self, book_id: str) -> dict:
        _, out, _ = self._run(["info", book_id, "--json"])
        data = self._parse_json(out)
        return data if isinstance(data, dict) else {}

    def chapters(self, book_id: str, all_chapters: bool = True) -> list[dict]:
        args = ["chapters", book_id, "--json"]
        if all_chapters:
            args.append("--all")
        _, out, _ = self._run(args)
        data = self._parse_json(out)
        return data if isinstance(data, list) else []

    def chapter(self, item_id: str, limit: int = 0) -> dict:
        args = ["chapter", item_id, "--json"]
        if limit:
            args += ["--limit", str(limit)]
        _, out, _ = self._run(args)
        data = self._parse_json(out)
        return data if isinstance(data, dict) else {}

    def download_stream(self, book_id: str, workers: int, cache: str,
                        on_line) -> tuple[bool, str]:
        """整本流式下载：自动以书名命名；每读到一行回调 on_line。"""
        args = ["download", book_id, "-w", str(workers), "--cache", cache]
        on_line("$ " + " ".join(args))
        try:
            proc = subprocess.Popen(
                [self.bin] + args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                **_proc_kwargs(),
            )
            last = ""
            for line in proc.stdout:
                line = line.rstrip()
                if line:
                    last = line
                    on_line(line)
            proc.wait()
            return proc.returncode == 0, last
        except Exception as e:  # noqa: BLE001
            return False, f"下载异常：{e}"


# ---------------------------------------------------------------------------
# 3. Flet 界面
# ---------------------------------------------------------------------------

def main(page: ft.Page):
    page.title = "番茄CLI · fanqiecli 图形界面  v2.0"
    page.window_width = 1320
    page.window_height = 880
    page.padding = 14
    page.theme_mode = ft.ThemeMode.LIGHT

    cli_path = resolve_cli()
    cli = FanqieCLI(cli_path) if cli_path else None

    cache_dir = Path.cwd() / "fq_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    history_file = cache_dir / "search_history.json"

    # ---- 状态 ----
    state = {
        "books_all": [],      # 搜索拉取到的全部书籍（去重、原始顺序）
        "books": [],          # 当前页可见书籍
        "book": {},           # 当前点击展开的书籍
        "chapters": [],       # 当前页可见章节
        "chapters_all": [],   # 全量目录
        "checked": set(),      # 勾选的 book_id 集合
        "spage": 1,
        "cpage": 1,
        "busy": False,
        "tokens": [],        # 上次搜索分词
        "categories": [],     # 当前结果涉及的分类
        "elapsed": 0.0,
        "history": [],        # 搜索历史
    }

    # ---- 历史读写 ----
    def load_history():
        try:
            data = json.loads(history_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                state["history"] = [str(x) for x in data][:HISTORY_MAX]
        except Exception:
            state["history"] = []

    def save_history():
        try:
            history_file.write_text(
                json.dumps(state["history"], ensure_ascii=False, indent=0),
                encoding="utf-8",
            )
        except Exception:
            pass

    def push_history(kw: str):
        kw = kw.strip()
        if not kw:
            return
        hist = [x for x in state["history"] if x != kw]
        hist.insert(0, kw)
        state["history"] = hist[:HISTORY_MAX]
        save_history()

    load_history()

    # ---- 控件定义 ----
    keyword = ft.TextField(
        label="书名 / 作者 / 标签关键词（支持多词空格分隔）",
        width=360, on_submit=lambda e: do_search(None),
    )
    sort_dropdown = ft.Dropdown(
        label="排序", width=130, value="相关度优先",
        options=[
            ft.dropdown.Option("相关度优先"),
            ft.dropdown.Option("原始结果"),
            ft.dropdown.Option("书名"),
            ft.dropdown.Option("评分"),
            ft.dropdown.Option("字数"),
            ft.dropdown.Option("热度"),
        ],
        on_change=lambda e: render_books(),
    )
    category_dropdown = ft.Dropdown(
        label="分类", width=140, value="全部分类",
        options=[ft.dropdown.Option("全部分类")],
        on_change=lambda e: render_books(),
    )
    status = ft.Text("就绪", color=ft.Colors.GREY_600)

    # 全选 checkbox（表头）
    select_all = ft.Checkbox(label="", value=False, on_change=lambda e: toggle_all(e))

    # 结果表
    book_table = ft.DataTable(
        columns=[
            ft.DataColumn(select_all),
            ft.DataColumn(ft.Text("书名")),
            ft.DataColumn(ft.Text("作者")),
            ft.DataColumn(ft.Text("评分")),
            ft.DataColumn(ft.Text("字数")),
            ft.DataColumn(ft.Text("分类")),
            ft.DataColumn(ft.Text("操作")),
        ],
        rows=[],
        expand=True,
        column_spacing=16,
    )
    book_prev = ft.ElevatedButton("‹ 上一页", on_click=lambda e: goto_book_page(state["spage"] - 1))
    book_next = ft.ElevatedButton("下一页 ›", on_click=lambda e: goto_book_page(state["spage"] + 1))
    book_page_label = ft.Text("第 0/0 页 · 共 0 本", color=ft.Colors.GREY_600)

    history_row = ft.Row(controls=[], wrap=True, spacing=6)

    info_md = ft.Markdown("", selectable=True, expand=True)
    chapter_table = ft.DataTable(
        columns=[ft.DataColumn(ft.Text("#")), ft.DataColumn(ft.Text("章节"))],
        rows=[],
        expand=True,
    )
    chap_count = ft.Text("共 0 章", color=ft.Colors.GREY_600)
    chap_prev = ft.ElevatedButton("‹ 上一页", on_click=lambda e: goto_chap_page(state["cpage"] - 1))
    chap_next = ft.ElevatedButton("下一页 ›", on_click=lambda e: goto_chap_page(state["cpage"] + 1))
    chap_page_label = ft.Text("第 0/0 页", color=ft.Colors.GREY_600)
    reader = ft.Text("", selectable=True, size=15, expand=True)

    batch_btn = ft.ElevatedButton(
        "批量下载选中（0）", on_click=lambda e: do_download_selected(e),
        bgcolor=ft.Colors.INDIGO_400, color=ft.Colors.WHITE,
    )

    log_box = ft.Container(
        content=ft.ListView(controls=[], auto_scroll=True, expand=True),
        bgcolor="#1e1e1e", border_radius=8, padding=10, height=160,
    )

    def add_log(text: str, color: str = "#d4d4d4"):
        log_box.content.controls.append(ft.Text(text, color=color, size=12, font_family="Consolas"))
        page.update()

    def set_status(text: str):
        status.value = text
        page.update()

    # ---- 业务动作 ----
    def require_cli() -> bool:
        if not cli:
            page.open(ft.SnackBar(ft.Text("未找到 fanqie 二进制，请先安装 CLI。")))
            return False
        return True

    def _filtered_by_category(books: list[dict]) -> list[dict]:
        cat = category_dropdown.value or "全部分类"
        if cat == "全部分类":
            return list(books)
        return [b for b in books if cat in book_tag_list(b)]

    def _sorted(books: list[dict]) -> list[dict]:
        key = sort_dropdown.value
        tokens = state["tokens"]
        if key == "原始结果":
            # 保留 CLI 返回的原始顺序，不做任何重排/推介
            return list(books)
        if key == "书名":
            return sorted(books, key=lambda b: book_name(b))
        if key == "评分":
            return sorted(books, key=lambda b: book_score(b), reverse=True)
        if key == "字数":
            return sorted(books, key=lambda b: book_words(b) or book_chapters(b), reverse=True)
        if key == "热度":
            return sorted(books, key=lambda b: book_read_count(b), reverse=True)
        # 相关度优先：关键词命中 → 评分 → 热度（仅同档微调）
        scored = [(relevance(b, tokens)[0], b) for b in books]
        scored.sort(key=lambda x: (x[0], book_score(x[1]), book_read_count(x[1])), reverse=True)
        return [b for _, b in scored]

    def _book_row(b: dict, global_idx: int) -> ft.DataRow:
        bid = b.get("book_id") or ""
        name = book_name(b)
        author = book_author(b)
        score = b.get("score") or "—"
        category = book_category(b)
        chapters = book_chapters(b)
        words = book_words(b)
        word_label = fmt_words(words) if words > 0 else (f"{chapters}章" if chapters else "—")
        checked = bid in state["checked"]
        _, reasons = relevance(b, state["tokens"])
        # 书名旁只展示强命中来源，简介/角色等弱信号不在列表里打标
        show_reasons = [r for r in reasons if r in _STRONG_REASONS][:2]

        name_cell = ft.Row(
            controls=[
                ft.Text(name, width=180),
                *[ft.Text(r, size=11, color=ft.Colors.INDIGO_400) for r in show_reasons],
            ],
            spacing=6,
            wrap=True,
        )

        def on_check(e, b_id=bid):
            if e.control.value:
                state["checked"].add(b_id)
            else:
                state["checked"].discard(b_id)
            render_books()

        def on_download(_e, b_id=bid, b_name=name):
            download_one(b_id, b_name)

        return ft.DataRow(
            cells=[
                ft.DataCell(ft.Checkbox(value=checked, on_change=on_check)),
                ft.DataCell(name_cell),
                ft.DataCell(ft.Text(author, width=140)),
                ft.DataCell(ft.Text(str(score))),
                ft.DataCell(ft.Text(word_label)),
                ft.DataCell(ft.Text(str(category))),
                ft.DataCell(ft.ElevatedButton("下载", on_click=on_download, height=32)),
            ],
            on_select_changed=lambda e, bb=b: open_book(bb),
        )

    def render_history():
        history_row.controls.clear()
        if state["history"]:
            history_row.controls.append(ft.Text("最近搜索：", size=12, color=ft.Colors.GREY_600))
            for kw in state["history"]:
                history_row.controls.append(
                    ft.TextButton(kw, on_click=lambda e, k=kw: (setattr(keyword, "value", k), do_search(None)))
                )
            history_row.controls.append(
                ft.TextButton("清空", on_click=lambda e: (state["history"].clear(), save_history(), render_history(), page.update()))
            )
        page.update()

    def render_books():
        books = _sorted(_filtered_by_category(state["books_all"]))
        total = len(books)
        pages = max(1, (total + BOOK_PAGE_SIZE - 1) // BOOK_PAGE_SIZE)
        if state["spage"] > pages:
            state["spage"] = pages
        if state["spage"] < 1:
            state["spage"] = 1
        lo = (state["spage"] - 1) * BOOK_PAGE_SIZE
        hi = lo + BOOK_PAGE_SIZE
        page_books = books[lo:hi]
        state["books"] = page_books
        book_table.rows = [_book_row(b, lo + i) for i, b in enumerate(page_books)]
        elapsed = f" · 用时 {state['elapsed']:.1f}s" if state["elapsed"] > 0 else ""
        book_page_label.value = f"第 {state['spage']}/{pages} 页 · 共 {total} 本{elapsed}"
        book_prev.disabled = state["spage"] <= 1
        book_next.disabled = state["spage"] >= pages
        select_all.value = bool(total) and all(
            (b.get("book_id") or "") in state["checked"] for b in _filtered_by_category(state["books_all"])
        )
        batch_btn.text = f"批量下载选中（{len(state['checked'])}）"
        page.update()

    def goto_book_page(p: int):
        pages = max(1, (len(_filtered_by_category(state["books_all"])) + BOOK_PAGE_SIZE - 1) // BOOK_PAGE_SIZE)
        if 1 <= p <= pages:
            state["spage"] = p
            render_books()

    def toggle_all(e):
        if e.control.value:
            for b in _filtered_by_category(state["books_all"]):
                bid = b.get("book_id") or ""
                if bid:
                    state["checked"].add(bid)
        else:
            state["checked"].clear()
        render_books()

    def do_search(_e):
        if not require_cli():
            return
        kw = keyword.value.strip()
        if not kw:
            page.open(ft.SnackBar(ft.Text("请输入搜索关键词。")))
            return
        set_status("搜索中…")
        add_log(f"搜索：{kw}（智能分词：{', '.join(tokenize(kw)) or '—'}）", "#9cdcfe")

        def worker():
            t0 = time.time()
            try:
                books = cli.search(kw, SEARCH_PAGE_CAP)
                seen, dedup = set(), []
                for b in books:
                    bid = b.get("book_id") or ""
                    if bid and bid not in seen:
                        seen.add(bid)
                        dedup.append(b)
                state["books_all"] = dedup
                state["tokens"] = tokenize(kw)
                state["checked"].clear()
                state["book"] = {}
                state["spage"] = 1
                state["elapsed"] = time.time() - t0
                push_history(kw)

                # 分类标签下拉：汇总全部标签字段并去重
                cats, cseen = [], set()
                for b in dedup:
                    for c in book_tag_list(b):
                        if c and c not in cseen:
                            cseen.add(c)
                            cats.append(c)
                state["categories"] = cats
                category_dropdown.options = [ft.dropdown.Option("全部分类")] + [ft.dropdown.Option(c) for c in cats]
                category_dropdown.value = "全部分类"

                render_history()
                render_books()
                if dedup:
                    set_status(f"找到 {len(dedup)} 本")
                    add_log(f"返回 {len(dedup)} 条结果（已去重），耗时 {state['elapsed']:.1f}s", "#9cdcfe")
                else:
                    set_status("无匹配结果")
                    add_log("未找到匹配书籍，可尝试更换关键词或减少限定词。", "#f48771")
                    page.open(ft.SnackBar(ft.Text("未找到匹配书籍，可尝试更换关键词。")))
            except Exception as e:  # noqa: BLE001
                state["elapsed"] = time.time() - t0
                set_status("出错")
                add_log(f"搜索失败：{e}", "#f48771")
            finally:
                page.update()

        threading.Thread(target=worker, daemon=True).start()

    def open_book(b: dict):
        """点击书籍：右侧直接加载详情与目录。"""
        state["book"] = b
        load_detail(b)
        load_chapters(b)

    def load_detail(b: dict):
        book_id = b.get("book_id", "")
        if not book_id:
            return
        set_status("加载详情…")

        def worker():
            try:
                info = cli.info(book_id)
                if info:
                    state["book"] = info
                name = book_name(info or b)
                md = (
                    f"## 《{name}》\n\n"
                    f"- **作者**：{info.get('author') or book_author(b)}\n"
                    f"- **评分**：{info.get('score') or b.get('score') or '—'}\n"
                    f"- **分类**：{info.get('tags') or info.get('category') or book_tags(b) or '—'}\n"
                    f"- **章节数**：{info.get('serial_count') or book_chapters(b) or '—'}\n"
                    f"- **字数**：{fmt_words(info.get('word_number') or b.get('word_number'))}\n"
                    f"- **在读**：{info.get('sub_info') or info.get('read_cnt_text') or '—'}\n"
                    f"- **书号**：`{info.get('book_id') or book_id}`\n\n"
                    f"### 简介\n\n{info.get('abstract') or info.get('book_abstract_v2') or '（无简介）'}"
                )
                info_md.value = md
                set_status("详情已加载")
            except Exception as e:  # noqa: BLE001
                add_log(f"详情加载失败：{e}", "#f48771")
            finally:
                page.update()

        threading.Thread(target=worker, daemon=True).start()

    def _chap_row(c: dict, global_idx: int) -> ft.DataRow:
        return ft.DataRow(
            cells=[
                ft.DataCell(ft.Text(str(global_idx + 1), width=50)),
                ft.DataCell(ft.Text(c.get("title", ""))),
            ],
            on_select_changed=lambda e, gi=global_idx: state.update({"_sel": gi}),
        )

    def render_chapters():
        all_chs = state["chapters_all"]
        total = len(all_chs)
        pages = max(1, (total + CHAP_PAGE_SIZE - 1) // CHAP_PAGE_SIZE)
        if state["cpage"] > pages:
            state["cpage"] = pages
        if state["cpage"] < 1:
            state["cpage"] = 1
        lo = (state["cpage"] - 1) * CHAP_PAGE_SIZE
        hi = lo + CHAP_PAGE_SIZE
        page_chs = all_chs[lo:hi]
        state["chapters"] = page_chs
        chapter_table.rows = [_chap_row(c, lo + i) for i, c in enumerate(page_chs)]
        chap_count.value = f"共 {total} 章"
        chap_page_label.value = f"第 {state['cpage']}/{pages} 页"
        chap_prev.disabled = state["cpage"] <= 1
        chap_next.disabled = state["cpage"] >= pages
        page.update()

    def goto_chap_page(p: int):
        pages = max(1, (len(state["chapters_all"]) + CHAP_PAGE_SIZE - 1) // CHAP_PAGE_SIZE)
        if 1 <= p <= pages:
            state["cpage"] = p
            render_chapters()

    def load_chapters(b: dict):
        book_id = b.get("book_id", "")
        if not book_id:
            return
        set_status("加载目录…")

        def worker():
            try:
                chs = cli.chapters(book_id, all_chapters=True)
                state["chapters_all"] = chs
                state["chapters"] = chs[:CHAP_PAGE_SIZE]
                state["cpage"] = 1
                state["_sel"] = None
                render_chapters()
                set_status("目录已加载")
            except Exception as e:  # noqa: BLE001
                add_log(f"目录加载失败：{e}", "#f48771")
            finally:
                page.update()

        threading.Thread(target=worker, daemon=True).start()

    def do_read(_e):
        if not require_cli():
            return
        sel = state.get("_sel")
        if sel is None or not (0 <= sel < len(state["chapters_all"])):
            page.open(ft.SnackBar(ft.Text("请先在目录中选择一章。")))
            return
        chapter = state["chapters_all"][sel]
        item_id = chapter.get("item_id", "")
        title = chapter.get("title", "")
        set_status("加载正文…")

        def worker():
            try:
                data = cli.chapter(item_id)
                text = data.get("text") or data.get("content") or ""
                reader.value = f"**{title}**\n\n{text}"
                set_status("正文已加载")
            except Exception as e:  # noqa: BLE001
                add_log(f"正文加载失败：{e}", "#f48771")
            finally:
                page.update()

        threading.Thread(target=worker, daemon=True).start()

    def download_one(book_id: str, b_name: str = ""):
        if not require_cli():
            return
        if not book_id:
            return
        if state["busy"]:
            page.open(ft.SnackBar(ft.Text("正在下载中，请稍候…")))
            return
        cache = str(cache_dir)
        state["busy"] = True
        set_status(f"下载《{b_name}》…")
        add_log(f"──── 下载：{b_name}（{book_id}） ────", "#9cdcfe")

        def worker():
            try:
                ok, tail = cli.download_stream(
                    book_id, MAX_WORKERS, cache,
                    on_line=lambda line: add_log(line, "#d4d4d4"),
                )
                if ok:
                    set_status("下载完成")
                    add_log("✅ " + tail, "#89d185")
                    page.open(ft.SnackBar(ft.Text(f"下载完成。\n{tail}")))
                else:
                    set_status("下载失败")
                    add_log("❌ " + tail, "#f48771")
                    page.open(ft.SnackBar(ft.Text(f"下载失败：{tail}")))
            finally:
                state["busy"] = False
                page.update()

        threading.Thread(target=worker, daemon=True).start()

    def do_download_selected(_e):
        if not require_cli():
            return
        if state["busy"]:
            page.open(ft.SnackBar(ft.Text("正在下载中，请稍候…")))
            return
        entries = [b for b in state["books_all"] if (b.get("book_id") or "") in state["checked"]]
        if not entries:
            page.open(ft.SnackBar(ft.Text("请先勾选要下载的书籍。")))
            return
        cache = str(cache_dir)
        state["busy"] = True
        set_status(f"批量下载中（{len(entries)} 本）…")

        def worker():
            total = len(entries)
            done = 0
            for idx, b in enumerate(entries, start=1):
                bid = b.get("book_id") or ""
                bname = book_name(b)
                add_log(f"──── [{idx}/{total}] {bname}（{bid}） ────", "#9cdcfe")
                try:
                    ok, tail = cli.download_stream(
                        bid, MAX_WORKERS, cache,
                        on_line=lambda line: add_log(line, "#d4d4d4"),
                    )
                    if ok:
                        add_log("✅ " + tail, "#89d185")
                        done += 1
                    else:
                        add_log("❌ " + tail, "#f48771")
                except Exception as e:  # noqa: BLE001
                    add_log(f"❌ 异常：{e}", "#f48771")
            set_status(f"批量完成：{done}/{total} 本成功")
            add_log(f"==== 批量结束：{done}/{total} 本成功 ====", "#9cdcfe")
            page.open(ft.SnackBar(ft.Text(f"批量下载结束：{done}/{total} 本成功。")))
            state["busy"] = False
            page.update()

        threading.Thread(target=worker, daemon=True).start()

    # ---- 布局组装 ----
    search_bar = ft.Row(
        controls=[
            keyword, sort_dropdown, category_dropdown,
            ft.ElevatedButton("🔍 搜索", on_click=do_search),
            ft.Container(expand=True),
            status,
        ],
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )

    left_panel = ft.Container(
        content=ft.Column(
            controls=[
                ft.Row(
                    controls=[select_all, ft.Text("全选筛选结果", size=13, color=ft.Colors.GREY_600),
                              ft.Container(expand=True), book_prev, book_page_label, book_next],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                book_table,
            ],
            expand=True,
        ),
        border=ft.border.all(1, ft.Colors.OUTLINE_VARIANT), border_radius=8, padding=8,
    )

    tabs = ft.Tabs(
        expand=True,
        tabs=[
            ft.Tab(text="书籍详情", content=ft.Container(
                padding=10, content=ft.ListView(controls=[info_md], expand=True, auto_scroll=False))),
            ft.Tab(text="章节目录", content=ft.Column(
                controls=[
                    ft.Row([
                        ft.ElevatedButton("试读选中章节", on_click=do_read),
                        chap_prev, chap_page_label, chap_next,
                        ft.Container(expand=True), chap_count,
                    ]),
                    ft.Container(content=chapter_table, expand=True),
                ],
                expand=True,
            )),
            ft.Tab(text="正文阅读", content=ft.Container(
                padding=10, content=ft.ListView(controls=[reader], expand=True, auto_scroll=False))),
        ],
    )

    body = ft.Row(controls=[left_panel, ft.Container(expand=True, content=tabs, padding=4)], expand=True)

    download_panel = ft.Container(
        content=ft.Column(controls=[
            ft.Row(controls=[
                ft.Text("下载默认整本 · 最大并发 24 · 自动按书名命名", size=13, color=ft.Colors.GREY_600),
                ft.Container(expand=True),
                batch_btn,
            ]),
            log_box,
        ]),
        border=ft.border.all(1, ft.Colors.OUTLINE_VARIANT), border_radius=8, padding=10,
        margin=ft.margin.only(top=10),
    )

    page.add(search_bar, history_row, body, download_panel)

    if not cli_path:
        page.open(ft.SnackBar(ft.Text("未找到 fanqie，请先安装 CLI。")))


def run():
    frozen = getattr(sys, "frozen", False)
    if os.environ.get("FLET_WEB") or frozen:
        # 打包后 / 浏览器模式：起本地服务并在浏览器打开，免下载桌面运行时
        view = ft.AppView.WEB_BROWSER
    else:
        view = ft.AppView.FLET_APP
    ft.app(target=main, view=view)


if __name__ == "__main__":
    run()
