"""Unified CLI entrypoint for `kindle-ios-rescue`."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from . import __version__
from .auto_batch import run_auto_batch
from .ax_notebook import dump_foreground_notebook
from .backup import run_filtered_backup, unpack_kindle_sandbox
from .db_export import export_databases
from .device import run_doctor
from .html_import import import_app_html_dir
from .page_slicer import load_pages_from_logs, slice_book_from_pages
from .xcuitest import build_for_testing, run_xcuitest


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="kindle-ios-rescue",
        description=(
            "Offline lossless rescue tool for Kindle iOS library catalog, highlights, notes, and book text "
            "over USB (no OCR, bypasses 10% publisher clipping limit)."
        ),
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    # doctor
    sp = sub.add_parser("doctor", help="检查 USB iPhone、开发者模式、Xcode 与签名证书环境")
    sp.add_argument("--udid", default=None, help="指定 iPhone UDID（默认自动识别）")

    # backup
    sp = sub.add_parser("backup", help="仅过滤备份 Kindle iOS 沙盒（跳过照片/其他 App）并自动解包")
    sp.add_argument("--out", type=Path, default=Path("./kindle_export"), help="输出目录（默认 ./kindle_export）")
    sp.add_argument("--udid", default=None, help="指定 iPhone UDID（默认自动识别）")
    sp.add_argument("--skip-backup", action="store_true", help="跳过 USB 备份，仅解包已有的 backup/")
    sp.add_argument("--verbose", action="store_true", help="输出详细备份日志")

    # export-db
    sp = sub.add_parser("export-db", help="从解包后的 SQLite 导出完整书单、收藏夹与数据库自带笔记")
    sp.add_argument("--out", type=Path, default=Path("./kindle_export"), help="工作目录（默认 ./kindle_export）")

    # dump-notebook
    sp = sub.add_parser("dump-notebook", help="通过 iOS 原生无障碍树直采当前打开的 Kindle 笔记本高亮（零 OCR、突破 10%% 限制）")
    sp.add_argument("--book", required=True, help="书名（用于输出文件名和标题）")
    sp.add_argument("--asin", default="", help="书籍 ASIN（可选，用于区分文件名）")
    sp.add_argument("--out", type=Path, default=Path("./kindle_export"), help="输出目录（默认 ./kindle_export）")
    sp.add_argument("--udid", default=None, help="指定 iPhone UDID（默认自动识别）")
    sp.add_argument("--limit", type=int, default=0, help="最多采集原始节点数（0 为不限）")
    sp.add_argument("--merge", action="store_true", help="与已有 raw.json 合并去重（断点续采）")
    sp.add_argument("--reverse", action="store_true", help="从当前屏幕底部倒序向上扫描")

    # dump-pages
    sp = sub.add_parser(
        "dump-pages",
        help="通过 XCUITest 自动翻页采集无损整书纯文本，并按精确字节偏移还原个人文档(PDOC)全部高亮",
    )
    sp.add_argument("--book", required=True, help="书名")
    sp.add_argument("--asin", required=True, help="书籍 ASIN / BookID")
    sp.add_argument("--out", type=Path, default=Path("./kindle_export"), help="输出目录（默认 ./kindle_export）")
    sp.add_argument("--udid", default=None, help="指定 iPhone UDID（默认自动识别）")
    sp.add_argument("--team-id", default=None, help="Apple Development Team ID（10 位字母数字，单证书时自动识别）")
    sp.add_argument("--bundle-id", default="org.example.kindlegrabhost", help="自定义签名 Bundle ID 前缀")
    sp.add_argument("--xcode-project", type=Path, default=None, help="自定义 KindleGrabber.xcodeproj 路径")
    sp.add_argument("--max-end", type=int, default=0, help="到达此字节偏移后自动停止（默认自动从数据库计算最后一条高亮偏移+2000）")
    sp.add_argument("--max-pages", type=int, default=2000, help="最大翻页数上限（默认 2000）")
    sp.add_argument("--append-logs", nargs="*", type=Path, default=[], help="与之前分段采集的日志文件一并合并切片")

    # slice
    sp = sub.add_parser("slice", help="离线将已采集的翻页日志切片还原为高亮 Markdown 和整书纯文本")
    sp.add_argument("--book", required=True, help="书名")
    sp.add_argument("--asin", required=True, help="书籍 ASIN")
    sp.add_argument("--logs", nargs="+", type=Path, required=True, help="一个或多个 XCUITest 翻页日志文件")
    sp.add_argument("--out", type=Path, default=Path("./kindle_export"), help="输出目录（默认 ./kindle_export）")

    # auto
    sp = sub.add_parser("auto", help="全自动无人值守批量采集所有待补全的本地 Kindle 书籍")
    sp.add_argument("--out", type=Path, default=Path("./kindle_export"), help="工作目录（默认 ./kindle_export）")
    sp.add_argument("--udid", default=None, help="指定 iPhone UDID（默认自动识别）")
    sp.add_argument("--team-id", default=None, help="Apple Development Team ID（单证书时自动识别）")
    sp.add_argument("--bundle-id", default="org.example.kindlegrabhost", help="自定义签名 Bundle ID 前缀")
    sp.add_argument("--xcode-project", type=Path, default=None, help="自定义 KindleGrabber.xcodeproj 路径")
    sp.add_argument("--asins", nargs="*", default=None, help="仅处理指定的 ASIN 列表")
    sp.add_argument("--include-done", action="store_true", help="重新采集已完成的书籍")

    # import-html
    sp = sub.add_parser("import-html", help="将 Kindle App 手动导出的 .html 笔记本批量转为 Markdown")
    sp.add_argument("--html-dir", type=Path, required=True, help="包含 .html 文件的目录")
    sp.add_argument("--out", type=Path, default=Path("./kindle_export"), help="输出目录（默认 ./kindle_export）")

    return p


def _infer_max_end(out_dir: Path, asin: str) -> int:
    notes_json = out_dir / "notes_all.json"
    if not notes_json.exists():
        return 10_000_000
    notes = json.loads(notes_json.read_text(encoding="utf-8"))
    ends = [
        int(n["end_pos"])
        for n in notes
        if n.get("asin") == asin and n.get("end_pos") is not None
    ]
    return (max(ends) + 2000) if ends else 10_000_000


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "doctor":
        return run_doctor(args.udid)

    if args.command == "backup":
        if not args.skip_backup:
            asyncio.run(run_filtered_backup(args.out, udid=args.udid, verbose=args.verbose))
        unpack_kindle_sandbox(args.out, udid=args.udid)
        return 0

    if args.command == "export-db":
        export_databases(args.out)
        return 0

    if args.command == "dump-notebook":
        asyncio.run(
            dump_foreground_notebook(
                book_name=args.book,
                out_dir=args.out,
                asin=args.asin,
                udid=args.udid,
                limit=args.limit,
                merge=args.merge,
                reverse=args.reverse,
            )
        )
        return 0

    if args.command == "dump-pages":
        max_end = args.max_end if args.max_end > 0 else _infer_max_end(args.out, args.asin)
        proj = build_for_testing(
            udid=args.udid,
            team_id=args.team_id,
            bundle_id=args.bundle_id,
            xcode_project=args.xcode_project,
        )
        log_path = args.out / "logs" / f"pages_{args.asin}.log"
        print(f"开始自动翻页采集《{args.book}》（目标字节偏移上限={max_end}，最大页数={args.max_pages}）...", flush=True)
        print("请确保 iPhone 上 Kindle App 当前正停留在目标书籍的起始阅读页面！", flush=True)
        rc, _ = run_xcuitest(
            "testDumpPages",
            {"KINDLE_MAX_END": str(max_end), "KINDLE_MAX_PAGES": str(args.max_pages)},
            udid=args.udid,
            xcode_project=proj,
            log_path=log_path,
            stream=True,
        )
        all_logs = list(args.append_logs) + [log_path]
        pages = load_pages_from_logs(all_logs)
        md_path, book_md, hits, tot = slice_book_from_pages(
            book_name=args.book,
            asin=args.asin,
            pages=pages,
            out_dir=args.out,
            write_book_text=True,
        )
        print(f"\n切片完成：{hits} / {tot} 条高亮已精准还原！")
        print(f"高亮笔记：{md_path}")
        if book_md:
            print(f"整书正文：{book_md}")
        return 0 if rc == 0 else rc

    if args.command == "slice":
        pages = load_pages_from_logs(args.logs)
        md_path, book_md, hits, tot = slice_book_from_pages(
            book_name=args.book,
            asin=args.asin,
            pages=pages,
            out_dir=args.out,
            write_book_text=True,
        )
        print(f"共加载 {len(pages)} 页，精准还原高亮 {hits} / {tot} 条。")
        print(f"高亮笔记：{md_path}")
        if book_md:
            print(f"整书正文：{book_md}")
        return 0

    if args.command == "auto":
        run_auto_batch(
            out_dir=args.out,
            udid=args.udid,
            team_id=args.team_id,
            bundle_id=args.bundle_id,
            xcode_project=args.xcode_project,
            filter_asins=args.asins,
            include_done=args.include_done,
        )
        return 0

    if args.command == "import-html":
        import_app_html_dir(args.html_dir, args.out)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
