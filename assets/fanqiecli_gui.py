# -*- coding: utf-8 -*-
"""
fanqiecli GUI —— 番茄小说 CLI 图形界面（Flet 版）
=================================================
基于本机已安装的 `fanqie` 单文件二进制，用 Flet 封装：
  - 搜书：拉取全部可获取结果并去重，按书名 / 评分 / 字数排序，每页 10 本翻页
  - 勾选（单选 / 全选）+ 行内下载按钮，批量下载勾选结果
  - 点击书籍即右侧直显详情与章节目录，目录分页、单章正文试读
  - 整本下载，固定最大并发；后台线程执行 CLI，界面不卡死；缓存续传由 CLI 负责

依赖：flet 0.27.x（pip install flet==0.27.6）；运行前提是本机已装好 fanqie 二进制。

运行：
    python fanqiecli_gui.py                      # 桌面窗口
    set FLET_WEB=1 && python fanqiecli_gui.py   # 浏览器中打开
"""

import os
import sys
import json
import shutil
import subprocess
import threading
from pathlib import Path

import flet as ft

# ---------------------------------------------------------------------------
# 1. 常量与 CLI 调用封装
# ---------------------------------------------------------------------------

CANDIDATE_BINS = [
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "fanqie", "bin", "fanqie.exe"),
    os.path.expanduser("~/.local/bin/fanqie"),
    shutil.which("fanqie") or "",
]

SEARCH_PAGE_CAP = 50     # 结果拉取页数上限；CLI 在无更多结果时自动停止，尽量取全部结果
MAX_WORKERS = 24         # 默认最大并发
BOOK_PAGE_SIZE = 10      # 搜索结果每页条数
CHAP_PAGE_SIZE = 100     # 目录每页条数


def resolve_cli() -> str:
    for p in CANDIDATE_BINS:
        if p and os.path.exists(p):
            return p
    return shutil.which("fanqie") or ""


def _to_int(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        return None


def book_name(b: dict) -> str:
    return b.get("original_book_name") or b.get("book_name") or "未知"


def book_score(b: dict) -> float:
    try:
        return float(b.get("score") or 0)
    except (TypeError, ValueError):
        return 0.0


def book_words(b: dict) -> int:
    return _to_int(str(b.get("word_number") or 0)) or 0


def fmt_words(w) -> str:
    n = _to_int(str(w)) or 0
    if n <= 0:
        return "—"
    if n >= 10000:
        return f"{n / 10000:.1f}万"
    return str(n)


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
        _, out, _ = self._run(["search", keyword, "--pages", str(pages), "--json"])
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
# 2. Flet 界面
# ---------------------------------------------------------------------------

def main(page: ft.Page):
    page.title = "番茄CLI · fanqiecli 图形界面  v1.3.2"
    page.window_width = 1280
    page.window_height = 860
    page.padding = 14
    page.theme_mode = ft.ThemeMode.LIGHT

    cli_path = resolve_cli()
    cli = FanqieCLI(cli_path) if cli_path else None

    # ---- 状态 ----
    state = {
        "books_all": [],    # 搜索拉取到的全部书籍（去重、原始顺序）
        "books": [],        # 当前页可见书籍
        "book": {},         # 当前点击展开的书籍
        "chapters": [],     # 当前页可见章节
        "chapters_all": [], # 全量目录
        "checked": set(),   # 勾选的 book_id 集合
        "spage": 1,
        "cpage": 1,
        "busy": False,
    }

    # ---- 控件定义 ----
    keyword = ft.TextField(label="书名 / 作者关键词", width=280,
                           on_submit=lambda e: do_search(None))
    sort_dropdown = ft.Dropdown(
        label="排序", width=130, value="综合",
        options=[
            ft.dropdown.Option("综合"),
            ft.dropdown.Option("书名"),
            ft.dropdown.Option("评分"),
            ft.dropdown.Option("字数"),
        ],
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
        column_spacing=18,
    )
    # 搜索结果分页控件
    book_prev = ft.ElevatedButton("‹ 上一页", on_click=lambda e: goto_book_page(state["spage"] - 1))
    book_next = ft.ElevatedButton("下一页 ›", on_click=lambda e: goto_book_page(state["spage"] + 1))
    book_page_label = ft.Text("第 0/0 页 · 共 0 本", color=ft.Colors.GREY_600)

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

    def apply_sort(books: list[dict]) -> list[dict]:
        key = sort_dropdown.value
        if key == "书名":
            return sorted(books, key=lambda b: book_name(b))
        if key == "评分":
            return sorted(books, key=lambda b: book_score(b), reverse=True)
        if key == "字数":
            return sorted(books, key=lambda b: book_words(b), reverse=True)
        return list(books)

    def _book_row(b: dict, global_idx: int) -> ft.DataRow:
        bid = b.get("book_id") or ""
        name = book_name(b)
        author = b.get("author") or "—"
        score = b.get("score") or "—"
        category = b.get("category") or b.get("pure_category_tags") or "—"
        checked = bid in state["checked"]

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
                ft.DataCell(ft.Text(name, width=200)),
                ft.DataCell(ft.Text(author)),
                ft.DataCell(ft.Text(str(score))),
                ft.DataCell(ft.Text(fmt_words(b.get("word_number")))),
                ft.DataCell(ft.Text(str(category))),
                ft.DataCell(ft.ElevatedButton("下载", on_click=on_download, height=32)),
            ],
            on_select_changed=lambda e, bb=b: open_book(bb),
        )

    def render_books():
        all_books = apply_sort(state["books_all"])
        total = len(all_books)
        pages = max(1, (total + BOOK_PAGE_SIZE - 1) // BOOK_PAGE_SIZE)
        if state["spage"] > pages:
            state["spage"] = pages
        if state["spage"] < 1:
            state["spage"] = 1
        lo = (state["spage"] - 1) * BOOK_PAGE_SIZE
        hi = lo + BOOK_PAGE_SIZE
        page_books = all_books[lo:hi]
        state["books"] = page_books
        book_table.rows = [_book_row(b, lo + i) for i, b in enumerate(page_books)]
        book_page_label.value = (
            f"第 {state['spage']}/{pages} 页 · 共 {total} 本"
        )
        book_prev.disabled = state["spage"] <= 1
        book_next.disabled = state["spage"] >= pages
        # 表头全选状态：当前所有结果是否均已勾选
        select_all.value = bool(total) and all(
            (b.get("book_id") or "") in state["checked"] for b in state["books_all"]
        )
        batch_btn.text = f"批量下载选中（{len(state['checked'])}）"
        page.update()

    def goto_book_page(p: int):
        pages = max(1, (len(state["books_all"]) + BOOK_PAGE_SIZE - 1) // BOOK_PAGE_SIZE)
        if 1 <= p <= pages:
            state["spage"] = p
            render_books()

    def toggle_all(e):
        if e.control.value:
            for b in state["books_all"]:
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
        add_log(f"搜索：{kw}（拉取全部结果，上限 {SEARCH_PAGE_CAP} 页）", "#9cdcfe")

        def worker():
            try:
                books = cli.search(kw, SEARCH_PAGE_CAP)
                seen, dedup = set(), []
                for b in books:
                    bid = b.get("book_id") or ""
                    if bid and bid not in seen:
                        seen.add(bid)
                        dedup.append(b)
                state["books_all"] = dedup
                state["checked"].clear()
                state["book"] = {}
                state["spage"] = 1
                render_books()
                set_status(f"找到 {len(dedup)} 本")
                add_log(f"返回 {len(dedup)} 条结果（已去重）", "#9cdcfe")
            except Exception as e:  # noqa: BLE001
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
                    f"- **作者**：{info.get('author') or b.get('author') or '—'}\n"
                    f"- **评分**：{info.get('score') or b.get('score') or '—'}\n"
                    f"- **分类**：{info.get('tags') or info.get('category') or b.get('category') or b.get('pure_category_tags') or '—'}\n"
                    f"- **章节数**：{info.get('serial_count') or '—'}\n"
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
        cache = str(Path.cwd() / "fq_cache")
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
        cache = str(Path.cwd() / "fq_cache")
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
            keyword, sort_dropdown,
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
                    controls=[select_all, ft.Text("全选本页结果", size=13, color=ft.Colors.GREY_600),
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

    page.add(search_bar, body, download_panel)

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
