"""Fully unattended hybrid batch exporter: XCUITest (open/jump/scroll) + AccessibilityAudit (lossless dump)."""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

from .ax_notebook import dump_foreground_notebook
from .db_export import safe_filename
from .page_slicer import slice_book_from_pages
from .xcuitest import build_for_testing, run_xcuitest


def derive_search_query(title: str) -> str:
    """Derive a concise search query by stripping subtitles & parenthetical marketing blurbs."""
    q = re.split(r"[：:（(【\[]", title, maxsplit=1)[0].strip()
    if len(q) < 2:
        q = title.strip()
    return q[:28]


def current_md_status(out_dir: Path, asin: str) -> tuple[int, bool]:
    md_dir = out_dir / "notes_full_markdown"
    if not md_dir.exists():
        return 0, False
    cands = list(md_dir.glob(f"*__{asin}.md"))
    if not cands:
        return 0, False
    txt = cands[0].read_text(encoding="utf-8")
    cnt = txt.count("\n### ")
    has_ph = ("点按以查看电子书中的标注" in txt) or ("Tap to view highlight" in txt)
    return cnt, has_ph


def collect_pending_books(out_dir: Path, filter_asins: set[str] | None = None, include_done: bool = False) -> list[dict]:
    """Identify all locally downloaded books with highlights missing text in SQLite."""
    notes_json = out_dir / "notes_all.json"
    if not notes_json.exists():
        raise FileNotFoundError(
            f"找不到 {notes_json}。请先运行 `kindle-ios-rescue backup` 和 `kindle-ios-rescue export-db`。"
        )
    notes = json.loads(notes_json.read_text(encoding="utf-8"))
    by_asin: dict[str, list[dict]] = {}
    for n in notes:
        by_asin.setdefault(n["asin"], []).append(n)

    tasks: list[dict] = []
    for asin, items in sorted(by_asin.items(), key=lambda kv: -len(kv[1])):
        if filter_asins and asin not in filter_asins:
            continue
        hl = [i for i in items if i.get("type") in ("highlight", "note")]
        if not hl:
            continue
        if not items[0].get("downloaded_locally"):
            continue
        db_txt = sum(1 for i in hl if i.get("has_text"))
        if db_txt >= len(hl):
            continue
        done_cnt, has_ph = current_md_status(out_dir, asin)
        if not include_done and done_cnt >= len(hl) and not has_ph:
            continue
        title = items[0].get("title") or asin
        tasks.append(
            {
                "asin": asin,
                "title": title,
                "query": derive_search_query(title),
                "expected": len(hl),
                "done": done_cnt,
                "content_type": items[0].get("content_type") or "",
            }
        )
    return tasks


def run_auto_batch(
    out_dir: Path,
    udid: str | None = None,
    team_id: str | None = None,
    bundle_id: str = "org.example.kindlegrabhost",
    xcode_project: Path | None = None,
    filter_asins: list[str] | None = None,
    include_done: bool = False,
) -> None:
    """Run fully unattended export across all pending downloaded Kindle books."""
    tasks = collect_pending_books(
        out_dir,
        filter_asins=set(filter_asins) if filter_asins else None,
        include_done=include_done,
    )
    if not tasks:
        print("所有已下载本地且包含高亮的书籍均已完成无损正文导出！无需继续。", flush=True)
        return

    print(f"共检测到 {len(tasks)} 本待自动导出的本地书籍：", flush=True)
    for t in tasks:
        print(f"  - {t['asin']:<34} ({t['done']}/{t['expected']}) {t['title']}  [搜索词: {t['query']}]", flush=True)

    proj = build_for_testing(udid=udid, team_id=team_id, bundle_id=bundle_id, xcode_project=xcode_project)
    t_all = time.time()
    summary: list[tuple[str, str, int, int, str]] = []

    for idx, t in enumerate(tasks, 1):
        asin = t["asin"]
        title = t["title"]
        query = t["query"]
        expected = t["expected"]
        t0 = time.time()
        print(f"\n==================== [{idx}/{len(tasks)}] {title} ({asin}, 目标 {expected} 条) ====================", flush=True)

        rc, out = run_xcuitest(
            "testOpenBookNotebook",
            {"KINDLE_ASIN": asin, "KINDLE_QUERY": query},
            udid=udid,
            xcode_project=proj,
        )
        if f"KINDLE_OPEN_OK:{asin}" not in out:
            print(f"  [ERROR] 打开笔记本失败 (rc={rc})，跳过本书。", flush=True)
            summary.append((asin, title, 0, expected, "OPEN_FAIL"))
            continue
        print(f"  [1] 已自动打开笔记本 ({time.time()-t0:.1f}s)", flush=True)

        raw_dir = out_dir / "ax_exported"
        existing_raw = list(raw_dir.glob(f"*__{asin}.raw.json")) if raw_dir.exists() else []
        dump_title = existing_raw[0].name.replace(f"__{asin}.raw.json", "") if existing_raw else title

        asyncio.run(
            dump_foreground_notebook(
                book_name=dump_title,
                out_dir=out_dir,
                asin=asin,
                udid=udid,
                merge=bool(existing_raw),
            )
        )
        cnt, has_ph = current_md_status(out_dir, asin)
        print(f"  [2] 无障碍树直采结果: {cnt}/{expected} (占位符={has_ph})", flush=True)

        if has_ph:
            if expected <= 5:
                print("  [3] 检测到个人文档占位符且高亮数 <= 5，自动跳页直采...", flush=True)
                _rc3, out3 = run_xcuitest(
                    "testJumpPdocHighlight",
                    {"KINDLE_ASIN": asin, "KINDLE_TITLE": title},
                    udid=udid,
                    xcode_project=proj,
                )
                pages = [
                    json.loads(ln.split("KINDLE_PDOC_PAGE:", 1)[1])
                    for ln in out3.splitlines()
                    if "KINDLE_PDOC_PAGE:" in ln
                ]
                md_path, _bmd, hits, _tot = slice_book_from_pages(
                    book_name=title,
                    asin=asin,
                    pages=pages,
                    out_dir=out_dir,
                    write_book_text=False,
                )
                print(f"  [3] 个人文档还原完成: {hits}/{expected} -> {md_path.name}", flush=True)
                summary.append((asin, title, hits, expected, "PDOC_OK" if hits >= expected else "PDOC_PARTIAL"))
            else:
                print(
                    f"  [INFO] 本书为多高亮个人文档（{expected} 条占位符），请对其运行全书自动翻页命令：\n"
                    f"         kindle-ios-rescue dump-pages --book \"{title}\" --asin {asin} --out {out_dir}",
                    flush=True,
                )
                summary.append((asin, title, 0, expected, "NEEDS_DUMP_PAGES"))
            continue

        # If forward scan wrapped early (Kindle UICollectionView focus bug on some long books),
        # fast-scroll to bottom (100%) and reverse-scan upward from the last highlight to merge!
        if cnt < expected:
            print(f"  [3] 正向扫描提前回卷 ({cnt}/{expected})，自动滑到底部执行反向补全...", flush=True)
            run_xcuitest(
                "testScrollNotebookDown",
                {"KINDLE_TARGET_PCT": "100"},
                udid=udid,
                xcode_project=proj,
            )
            asyncio.run(
                dump_foreground_notebook(
                    book_name=dump_title,
                    out_dir=out_dir,
                    asin=asin,
                    udid=udid,
                    merge=True,
                    reverse=True,
                )
            )
            cnt, _ = current_md_status(out_dir, asin)
            print(f"  [3] 反向补全后: {cnt}/{expected}", flush=True)

        status = "COMPLETE" if cnt >= expected else f"PARTIAL({cnt}/{expected})"
        summary.append((asin, title, cnt, expected, status))

    print(f"\n==================== 批处理结束（总耗时 {time.time()-t_all:.1f}s）====================", flush=True)
    for asin, title, cnt, exp, st in summary:
        print(f"  {st:<16} {cnt:>4}/{exp:<4} | {asin:<34} | {title}", flush=True)
