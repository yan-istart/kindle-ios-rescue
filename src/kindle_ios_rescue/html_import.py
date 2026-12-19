"""Optional helper: convert Kindle App exported `.html` notebook files into clean Markdown."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from pathlib import Path

from .db_export import safe_filename


class KindleHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.cls_stack: list[str] = []
        self.buf: list[str] = []
        self.title = ""
        self.authors = ""
        self.entries: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        cls = dict(attrs).get("class") or ""
        self.cls_stack.append(cls)
        if cls in ("bookTitle", "authors", "sectionHeading", "noteHeading", "noteText"):
            self.buf = []

    def handle_data(self, data: str) -> None:
        if any(c in ("bookTitle", "authors", "sectionHeading", "noteHeading", "noteText") for c in self.cls_stack):
            self.buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if not self.cls_stack:
            return
        cls = self.cls_stack.pop()
        if cls in ("bookTitle", "authors", "sectionHeading", "noteHeading", "noteText"):
            txt = re.sub(r"\s+", " ", html.unescape("".join(self.buf))).strip()
            self.buf = []
            if cls == "bookTitle":
                self.title = txt
            elif cls == "authors":
                self.authors = txt
            elif txt:
                self.entries.append((cls, txt))


def import_app_html_dir(html_dir: Path, out_dir: Path) -> int:
    md_dir = out_dir / "notes_full_markdown"
    md_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(html_dir.glob("*.html")) + sorted(html_dir.glob("*.htm"))
    if not files:
        print(f"未在 {html_dir} 中找到 .html 导出文件。")
        return 0

    for fp in files:
        p = KindleHTMLParser()
        p.feed(fp.read_text(encoding="utf-8", errors="replace"))
        title = p.title or fp.stem
        lines = [f"# {title}", ""]
        if p.authors:
            lines.append(f"- **作者**：{p.authors}")
        lines.append(f"- **来源**：Kindle App 导出 HTML (`{fp.name}`)")
        lines.append("")

        cnt = 0
        for kind, txt in p.entries:
            if kind == "sectionHeading":
                lines.extend(["", f"## {txt}", ""])
            elif kind == "noteHeading":
                cnt += 1
                lines.append(f"### {cnt}. {txt}")
                lines.append("")
            elif kind == "noteText":
                lines.append(f"> {txt}")
                lines.append("")

        out_md = md_dir / f"{safe_filename(title)}__html.md"
        out_md.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
        print(f"已转换：{fp.name} -> {out_md.name} ({cnt} 条)")
    return len(files)
