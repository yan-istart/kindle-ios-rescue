"""Slice exact highlights from Kindle XCUITest `pageDetails` UTF-8 byte offsets and reconstruct full book text."""

from __future__ import annotations

import json
import plistlib
import re
import sqlite3
from pathlib import Path

from .db_export import find_sandbox_paths, safe_filename


def decode_color(meta_blob: bytes | None) -> str:
    if not meta_blob:
        return ""
    try:
        p = plistlib.loads(meta_blob)
        objs = p.get("$objects", [])
        for i, o in enumerate(objs):
            if o == "mchl_color" and i + 1 < len(objs) and isinstance(objs[i + 1], str):
                return objs[i + 1]
    except Exception:
        pass
    return ""


def load_pages_from_logs(log_paths: list[Path]) -> list[dict]:
    """Merge KINDLE_PAGE_JSON / KINDLE_PDOC_PAGE lines from one or more XCUITest logs."""
    by_start: dict[int, dict] = {}
    for lp in log_paths:
        if not lp.exists():
            continue
        for line in lp.read_text(encoding="utf-8", errors="replace").splitlines():
            j = None
            for prefix in ("KINDLE_PAGE_JSON:", "KINDLE_PDOC_PAGE:"):
                if prefix in line:
                    j = json.loads(line.split(prefix, 1)[1])
                    break
            if j is None and line.startswith("{") and '"identifier"' in line:
                j = json.loads(line)
            if not j:
                continue
            ident = j.get("identifier", "")
            m = re.search(r'"start":\{"short":(\d+)', ident)
            if not m:
                continue
            st = int(m.group(1))
            if st not in by_start or len(j.get("text", "")) > len(by_start[st].get("text", "")):
                by_start[st] = j
    return [by_start[k] for k in sorted(by_start)]


def build_paragraph_index(pages: list[dict]) -> list[tuple[int, str]]:
    """Build a sorted (utf8_byte_offset, paragraph_text) index from `pageDetails.words`."""
    para_map: dict[int, str] = {}
    for p in pages:
        ident = p.get("identifier", "")
        if ident.startswith("pageDetails:"):
            try:
                d = json.loads(ident[len("pageDetails:") :])
            except Exception:
                continue
            for w in d.get("words", []):
                pos = w.get("position", {}).get("short")
                word = w.get("word", "")
                if pos is not None and word:
                    if pos not in para_map or len(word) > len(para_map[pos]):
                        para_map[pos] = word
    return sorted(para_map.items())


def slice_by_offset(paras: list[tuple[int, str]], pages: list[dict], s: int, e: int) -> str:
    """Slice exact UTF-8 byte range [s, e) from indexed paragraphs with page-level fallback."""
    chunks: list[str] = []
    for ppos, ptxt in paras:
        pb = ptxt.encode("utf-8")
        pend = ppos + len(pb)
        if pend <= s:
            continue
        if ppos >= e:
            break
        lo = max(0, s - ppos)
        hi = min(len(pb), e - ppos)
        if hi > lo:
            seg = pb[lo:hi].decode("utf-8", errors="ignore").strip()
            if seg:
                chunks.append(seg)
    if chunks:
        return "\n".join(chunks).strip()

    for p in pages:
        ident = p.get("identifier", "")
        m1 = re.search(r'"start":\{"short":(\d+)', ident)
        m2 = re.search(r'"end":\{"short":(\d+)', ident)
        if not (m1 and m2):
            continue
        ps, pe = int(m1.group(1)), int(m2.group(1))
        if pe >= s and ps <= e:
            tb = p.get("text", "").encode("utf-8")
            lo = max(0, s - ps)
            hi = min(len(tb), e - ps)
            if hi > lo:
                seg = tb[lo:hi].decode("utf-8", errors="ignore").strip()
                if seg:
                    return seg
    return ""


def slice_book_from_pages(
    book_name: str,
    asin: str,
    pages: list[dict],
    out_dir: Path,
    write_book_text: bool = True,
) -> tuple[Path, Path | None, int, int]:
    """Slice all highlights for `asin` from AnnotationStorage using captured `pages`."""
    _, _, anno_db, ksdk_dbs = find_sandbox_paths(out_dir)
    paras = build_paragraph_index(pages)
    fname = f"{safe_filename(book_name)}__{asin}"

    jsonl_path = out_dir / "ax_exported" / f"{fname}.pages.jsonl"
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    with jsonl_path.open("w", encoding="utf-8") as f:
        for p in pages:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")

    book_md: Path | None = None
    if write_book_text and paras:
        books_txt_dir = out_dir / "books_text"
        books_txt_dir.mkdir(parents=True, exist_ok=True)
        book_md = books_txt_dir / f"{fname}.md"
        book_lines = [
            f"# {book_name}",
            "",
            f"- **ASIN**：`{asin}`",
            f"- **已采集页数**：{len(pages)} 页 / {len(paras)} 段",
            "",
        ]
        for _, ptxt in paras:
            book_lines.append(ptxt.strip())
            book_lines.append("")
        book_md.write_text("\n".join(book_lines), encoding="utf-8")

    book_id = f"A:{asin}-0"
    ca = sqlite3.connect(anno_db)
    rows = ca.execute(
        """
        SELECT ZRAWANNOTATIONTYPE, ZRAWSTART, ZRAWEND, ZUSERTEXT, ZMETADATA
        FROM ZANNOTATION
        WHERE ZRAWBOOKID = ? AND ZRAWANNOTATIONTYPE IN ('highlight', 'note', 'bookmark')
        ORDER BY COALESCE(ZRAWSTART, ZRAWPOSITION, 0)
        """,
        (book_id,),
    ).fetchall()

    ksdk_map: dict[tuple[str, int], tuple[str, str]] = {}
    for kdb in ksdk_dbs:
        if not kdb.exists():
            continue
        ck = sqlite3.connect(kdb)
        try:
            krows = ck.execute(
                "SELECT serialized_payload FROM local_edit WHERE dataset_id LIKE ? AND dataset IN (1,2,3)",
                (f"{asin}%",),
            ).fetchall()
        except sqlite3.OperationalError:
            continue
        for (payload,) in krows:
            s = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else (payload or "")
            try:
                j = json.loads(s)
                atype = (j.get("type") or "").lower()
                sp = j.get("start_position", {}).get("shortPosition")
                jm = json.loads(j.get("json_metadata") or "{}")
                if sp is not None:
                    ksdk_map[(atype, int(sp))] = (
                        jm.get("mchl_color") or "",
                        (jm.get("note_text") or "").strip(),
                    )
            except Exception:
                pass

    color_zh = {"yellow": "黄色", "pink": "粉色", "blue": "蓝色", "orange": "橙色", "cyan": "青色", "": "黄色"}
    md_lines = [
        f"# {book_name}",
        "",
        f"- **ASIN**：`{asin}`",
        "- **提取方式**：XCUITest 自动翻页 + `pageDetails` 精确 UTF-8 字节偏移还原（100% 原文，零 OCR）",
        f"- **总条目数**：**{len(rows)} 条**",
        "",
    ]

    hit_count = 0
    for idx, (atype, s, e, db_txt, meta) in enumerate(rows, 1):
        col = decode_color(meta)
        k_col, k_note = ksdk_map.get((atype, int(s)), ("", "")) if s is not None else ("", "")
        col = col or k_col
        sliced = slice_by_offset(paras, pages, int(s), int(e)) if (s is not None and e is not None) else ""
        db_clean = (db_txt or "").strip()
        if not sliced and re.sub(r"[\s。，、；：！？.,;:!?]+", "", db_clean):
            sliced = db_clean
        if sliced:
            hit_count += 1

        t_zh = {"highlight": f"标注 ({color_zh.get(col, col)})", "note": "笔记", "bookmark": "书签"}.get(atype, atype)
        md_lines.append(f"### {idx}. {t_zh} | 字节偏移 `{s}–{e}`")
        md_lines.append("")
        if sliced:
            for bl in sliced.splitlines():
                md_lines.append(f"> {bl}")
        else:
            page_txt = "\n".join(p.get("text", "").strip() for p in pages if p.get("text", "").strip()).strip()
            if len(rows) <= 3 and page_txt:
                md_lines.append("_（未能按字节精确切片，以下附对应页原文）_\n")
                for bl in page_txt.splitlines():
                    md_lines.append(f"> {bl}")
            else:
                md_lines.append("_（该位置未能对齐到页面文本，或为纯图片/漫画页）_")
        if k_note and k_note != sliced and re.sub(r"[\s。，、；：！？.,;:!?]+", "", k_note):
            if k_note not in sliced:
                md_lines.append("")
                md_lines.append(f"**备注/摘要**：{k_note}")
        md_lines.append("")

    md_path = out_dir / "notes_full_markdown" / f"{fname}.md"
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text("\n".join(md_lines).strip() + "\n", encoding="utf-8")
    return md_path, book_md, hit_count, len(rows)
