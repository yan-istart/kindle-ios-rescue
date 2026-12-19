"""Parse Kindle iOS SQLite databases (BookData.sqlite, AnnotationStorage, KSDK) into CSV/JSON/Markdown."""

from __future__ import annotations

import csv
import datetime as dt
import json
import plistlib
import re
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any


def find_sandbox_paths(out_dir: Path) -> tuple[Path, Path, Path, list[Path]]:
    """Auto-discover BookData.sqlite, AnnotationStorage, and any KSDK annotation DBs inside <out_dir>."""
    sandbox = out_dir / "extracted_sandbox" / "AppDomain-com.amazon.Lassen"
    if not sandbox.exists():
        # Fallback: search under extracted_sandbox
        cands = list((out_dir / "extracted_sandbox").glob("AppDomain-*Lassen*")) if (out_dir / "extracted_sandbox").exists() else []
        if cands:
            sandbox = cands[0]
        else:
            raise FileNotFoundError(
                f"找不到解包后的 Kindle 沙盒目录：{sandbox}。请先运行 `kindle-ios-rescue backup --out {out_dir}`。"
            )
    book_db = sandbox / "Library" / "Protected" / "BookData.sqlite"
    anno_db = sandbox / "Library" / "AnnotationStorage"
    ksdk_dbs = sorted((sandbox / "Library" / "KSDK").glob("*/ksdk_annotation_v1.db")) if (sandbox / "Library" / "KSDK").exists() else []
    return sandbox, book_db, anno_db, ksdk_dbs


def decode_nskeyed_archiver(blob: bytes | None) -> Any:
    if not blob:
        return None
    try:
        plist = plistlib.loads(blob)
    except Exception:
        return None
    if not isinstance(plist, dict) or "$objects" not in plist:
        return plist
    objs = plist["$objects"]

    def resolve(val: Any, depth: int = 0) -> Any:
        if depth > 20:
            return None
        if isinstance(val, plistlib.UID):
            idx = val.data
            if 0 <= idx < len(objs):
                return resolve(objs[idx], depth + 1)
            return None
        if val == "$null":
            return None
        if isinstance(val, dict):
            if "NS.keys" in val and "NS.objects" in val:
                return {
                    str(resolve(k, depth + 1)): resolve(v, depth + 1)
                    for k, v in zip(val["NS.keys"], val["NS.objects"])
                }
            if "NS.objects" in val:
                return [resolve(v, depth + 1) for v in val["NS.objects"]]
            if "NS.string" in val:
                return val["NS.string"]
            if "NS.time" in val:
                return val["NS.time"]
            return {k: resolve(v, depth + 1) for k, v in val.items() if k != "$class"}
        if isinstance(val, list):
            return [resolve(v, depth + 1) for v in val]
        return val

    top = plist.get("$top", {})
    root = top.get("root")
    return resolve(root) if root is not None else None


def flatten_text(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, list):
        parts = [flatten_text(x) for x in val]
        return "; ".join(p for p in parts if p)
    if isinstance(val, dict):
        parts = []
        for k, v in val.items():
            if k in ("$class", "$classname", "$classes"):
                continue
            t = flatten_text(v)
            if t:
                parts.append(t)
        return "; ".join(parts)
    return str(val).strip()


def fmt_ts(ts: int | float | None, is_ms: bool = False) -> str:
    if not ts or ts <= 0:
        return ""
    try:
        sec = ts / 1000.0 if is_ms else float(ts)
        if sec > 1e12:
            sec = sec / 1000.0
        d = dt.datetime.fromtimestamp(sec).astimezone()
        return d.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ""


def safe_filename(name: str, max_len: int = 85) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name).strip(" ._")
    if not name:
        name = "untitled"
    return name[:max_len].rstrip(" ._")


def book_id_to_asin(book_id: str) -> str:
    m = re.match(r"^A:([A-Za-z0-9]+)-\d+$", book_id or "")
    return m.group(1) if m else (book_id or "")


def load_books(book_db: Path) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]]]:
    conn = sqlite3.connect(book_db)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    col_names: dict[int, str] = {}
    try:
        for row in cur.execute("SELECT Z_PK, ZNAME FROM ZCOLLECTIONV2"):
            col_names[row["Z_PK"]] = row["ZNAME"] or f"Collection_{row['Z_PK']}"
    except sqlite3.OperationalError:
        pass

    book_pk_to_cols: dict[int, list[str]] = defaultdict(list)
    col_to_book_ids: dict[str, list[str]] = defaultdict(list)
    pk_to_bid: dict[int, str] = {}
    for row in cur.execute("SELECT Z_PK, ZBOOKID FROM ZBOOK"):
        pk_to_bid[row["Z_PK"]] = row["ZBOOKID"]

    try:
        for row in cur.execute("SELECT ZBOOK, ZCOLLECTION FROM ZCOLLECTIONITEM ORDER BY ZRAWORDER"):
            bpk = row["ZBOOK"]
            cpk = row["ZCOLLECTION"]
            cname = col_names.get(cpk)
            if cname and bpk in pk_to_bid:
                if cname not in book_pk_to_cols[bpk]:
                    book_pk_to_cols[bpk].append(cname)
                col_to_book_ids[cname].append(pk_to_bid[bpk])
    except sqlite3.OperationalError:
        pass

    books: dict[str, dict[str, Any]] = {}
    for row in cur.execute("SELECT * FROM ZBOOK ORDER BY ZRAWLASTACCESSTIME DESC"):
        bid = row["ZBOOKID"]
        asin = book_id_to_asin(bid)
        meta = decode_nskeyed_archiver(row["ZSYNCMETADATAATTRIBUTES"]) or {}
        if not isinstance(meta, dict):
            meta = {}
        if isinstance(meta.get("attributes"), dict):
            meta = meta["attributes"]
        origins = decode_nskeyed_archiver(row["ZORIGINS"])

        title = row["ZDISPLAYTITLE"] or flatten_text(meta.get("title")) or asin
        author = flatten_text(meta.get("authors"))
        publisher = flatten_text(meta.get("publishers"))
        cde_type = flatten_text(meta.get("cde_contenttype"))
        if not cde_type:
            bt = row["ZRAWBOOKTYPE"]
            cde_type = {10: "EBOK", 13: "PDOC", 16: "DICT"}.get(bt, f"TYPE_{bt}")
        purchase_date = flatten_text(meta.get("purchase_date"))
        pub_date = flatten_text(meta.get("publication_date")) or fmt_ts(row["ZRAWPUBLICATIONDATE"])
        origin_str = flatten_text(origins)

        st = row["ZRAWBOOKSTATE"]
        downloaded = st == 3
        cur_pos = row["ZRAWCURRENTPOSITION"] or 0
        max_pos = row["ZRAWMAXPOSITION"] or 0
        pct = round(min(100.0, (cur_pos / max_pos) * 100.0), 1) if max_pos and cur_pos else 0.0
        fsize = row["ZRAWFILESIZE"] or 0
        if not fsize and meta.get("content_size"):
            try:
                fsize = int(meta["content_size"])
            except Exception:
                pass

        books[bid] = {
            "book_id": bid,
            "asin": asin,
            "title": title,
            "author": author,
            "publisher": publisher,
            "content_type": cde_type,
            "raw_book_type": row["ZRAWBOOKTYPE"],
            "raw_book_state": st,
            "downloaded_locally": downloaded,
            "collections": book_pk_to_cols.get(row["Z_PK"], []),
            "purchase_date": purchase_date,
            "publication_date": pub_date,
            "origin": origin_str,
            "progress_pct": pct,
            "current_position": cur_pos,
            "max_position": max_pos,
            "last_access_time": fmt_ts(row["ZRAWLASTACCESSTIME"]),
            "file_size_bytes": fsize,
            "file_size_mb": round(fsize / (1024 * 1024), 2) if fsize else 0.0,
            "mime_type": row["ZMIMETYPE"] or "",
            "local_path": row["ZPATH"] or "",
        }

    return books, col_to_book_ids


def load_annotations(
    books: dict[str, dict[str, Any]],
    anno_db: Path,
    ksdk_dbs: list[Path],
) -> list[dict[str, Any]]:
    asin_to_bid: dict[str, str] = {}
    for bid, b in books.items():
        asin_to_bid.setdefault(b["asin"], bid)

    ksdk_by_key: dict[tuple[str, str, int], dict[str, Any]] = {}
    ksdk_only: list[dict[str, Any]] = []
    for kdb in ksdk_dbs:
        if not kdb.exists():
            continue
        ck = sqlite3.connect(kdb)
        try:
            rows = ck.execute(
                "SELECT annotation_id, action, dataset, dataset_id, serialized_payload, created_time, modified_time "
                "FROM local_edit WHERE dataset IN (1, 2, 3)"
            ).fetchall()
        except sqlite3.OperationalError:
            continue
        for _aid, _act, _ds, dsid, payload, ctime, mtime in rows:
            s = payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else (payload or "")
            try:
                j = json.loads(s)
            except Exception:
                continue
            asin = j.get("book_data", {}).get("asin") or str(dsid).split("-")[0]
            atype_raw = (j.get("type") or "").lower()
            atype = {"highlight": "highlight", "note": "note", "bookmark": "bookmark"}.get(atype_raw, atype_raw)
            start_pos = j.get("start_position", {}).get("shortPosition")
            end_pos = j.get("end_position", {}).get("shortPosition")
            jm_raw = j.get("json_metadata") or "{}"
            try:
                jm = json.loads(jm_raw) if isinstance(jm_raw, str) else (jm_raw or {})
            except Exception:
                jm = {}
            rec = {
                "asin": asin,
                "type": atype,
                "start": start_pos,
                "end": end_pos,
                "color": (jm.get("mchl_color") or "").strip(),
                "note_text": (jm.get("note_text") or "").strip(),
                "created_time": fmt_ts(j.get("created_time") or ctime, is_ms=True),
                "modified_time": fmt_ts(j.get("last_modified") or mtime, is_ms=True),
                "source": "ksdk_annotation_v1.db",
            }
            if start_pos is not None:
                ksdk_by_key[(asin, atype, int(start_pos))] = rec
            ksdk_only.append(rec)

    annotations: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, int]] = set()
    if anno_db.exists():
        ca = sqlite3.connect(anno_db)
        ca.row_factory = sqlite3.Row
        for row in ca.execute(
            """
            SELECT ZRAWBOOKID, ZRAWANNOTATIONTYPE, ZRAWSTART, ZRAWEND, ZRAWPOSITION, ZUSERTEXT, ZMETADATA
            FROM ZANNOTATION
            WHERE ZRAWANNOTATIONTYPE IN ('highlight', 'note', 'bookmark')
            ORDER BY ZRAWBOOKID, COALESCE(ZRAWSTART, ZRAWPOSITION, 0)
            """
        ):
            bid = row["ZRAWBOOKID"]
            asin = book_id_to_asin(bid)
            atype = row["ZRAWANNOTATIONTYPE"]
            start = row["ZRAWSTART"] if row["ZRAWSTART"] is not None else row["ZRAWPOSITION"]
            end = row["ZRAWEND"]
            text = (row["ZUSERTEXT"] or "").strip()
            meta = decode_nskeyed_archiver(row["ZMETADATA"])
            color = str(meta.get("mchl_color") or "") if isinstance(meta, dict) else ""

            key = (asin, atype, int(start)) if start is not None else None
            krec = ksdk_by_key.get(key) if key else None
            if key:
                seen_keys.add(key)
            if krec:
                if not color:
                    color = krec["color"]
                if not text and krec["note_text"]:
                    text = krec["note_text"].strip()

            meaningful_text = bool(re.sub(r"[\s。，、；：！？.,;:!?\"'“”‘’（）()\-]+", "", text))
            book = books.get(bid) or books.get(asin_to_bid.get(asin, ""))
            annotations.append(
                {
                    "book_id": bid,
                    "asin": asin,
                    "title": book["title"] if book else f"(Unknown {asin})",
                    "author": book["author"] if book else "",
                    "downloaded_locally": book["downloaded_locally"] if book else False,
                    "content_type": book["content_type"] if book else "",
                    "type": atype,
                    "start_pos": start,
                    "end_pos": end,
                    "color": color or ("yellow" if atype == "highlight" else ""),
                    "text": text if meaningful_text else "",
                    "has_text": meaningful_text,
                    "created_time": krec["created_time"] if krec else "",
                    "modified_time": krec["modified_time"] if krec else "",
                    "source": "AnnotationStorage+ksdk" if krec else "AnnotationStorage",
                }
            )

    for krec in ksdk_only:
        key = (krec["asin"], krec["type"], int(krec["start"])) if krec["start"] is not None else None
        if key and key in seen_keys:
            continue
        bid = asin_to_bid.get(krec["asin"], f"A:{krec['asin']}-0")
        book = books.get(bid)
        annotations.append(
            {
                "book_id": bid,
                "asin": krec["asin"],
                "title": book["title"] if book else f"(Unknown {krec['asin']})",
                "author": book["author"] if book else "",
                "downloaded_locally": book["downloaded_locally"] if book else False,
                "content_type": book["content_type"] if book else "",
                "type": krec["type"],
                "start_pos": krec["start"],
                "end_pos": krec["end"],
                "color": krec["color"],
                "text": krec["note_text"],
                "has_text": bool(krec["note_text"]),
                "created_time": krec["created_time"],
                "modified_time": krec["modified_time"],
                "source": krec["source"],
            }
        )

    return annotations


def export_databases(out_dir: Path) -> None:
    """Export library catalog, collections, and SQLite annotations into <out_dir>."""
    out_dir.mkdir(parents=True, exist_ok=True)
    _, book_db, anno_db, ksdk_dbs = find_sandbox_paths(out_dir)

    books, col_to_book_ids = load_books(book_db)
    annotations = load_annotations(books, anno_db, ksdk_dbs)

    ann_by_bid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in annotations:
        ann_by_bid[a["book_id"]].append(a)

    # 1. books_catalog.csv
    catalog_csv = out_dir / "books_catalog.csv"
    fieldnames = [
        "书名",
        "作者",
        "出版社",
        "ASIN",
        "BookID",
        "类型",
        "本地状态",
        "收藏夹",
        "阅读进度(%)",
        "文件大小(MB)",
        "高亮数",
        "笔记数",
        "已提取正文条数",
        "购买/添加时间",
        "出版日期",
        "最近阅读时间",
        "来源",
    ]
    sorted_books = sorted(
        books.values(),
        key=lambda b: (
            0 if b["content_type"] == "EBOK" else 1,
            0 if b["downloaded_locally"] else 1,
            -len(ann_by_bid.get(b["book_id"], [])),
            b["title"],
        ),
    )

    with catalog_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for b in sorted_books:
            anns = ann_by_bid.get(b["book_id"], [])
            w.writerow(
                {
                    "书名": b["title"],
                    "作者": b["author"],
                    "出版社": b["publisher"],
                    "ASIN": b["asin"],
                    "BookID": b["book_id"],
                    "类型": {"EBOK": "商店已购书", "PDOC": "个人文档", "DICT": "词典"}.get(
                        b["content_type"], b["content_type"]
                    ),
                    "本地状态": "已下载本地" if b["downloaded_locally"] else "未下载(云端)",
                    "收藏夹": " / ".join(b["collections"]),
                    "阅读进度(%)": b["progress_pct"],
                    "文件大小(MB)": b["file_size_mb"],
                    "高亮数": sum(1 for a in anns if a["type"] == "highlight"),
                    "笔记数": sum(1 for a in anns if a["type"] == "note"),
                    "已提取正文条数": sum(1 for a in anns if a["has_text"]),
                    "购买/添加时间": b["purchase_date"],
                    "出版日期": b["publication_date"],
                    "最近阅读时间": b["last_access_time"],
                    "来源": b["origin"],
                }
            )

    # 2. books_catalog.md
    eboks = [b for b in sorted_books if b["content_type"] == "EBOK"]
    pdocs = [b for b in sorted_books if b["content_type"] == "PDOC"]
    dicts = [b for b in sorted_books if b["content_type"] not in ("EBOK", "PDOC")]

    md_lines = [
        "# Kindle iOS 书目完整清单",
        "",
        f"- 导出时间：{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 书库总数：**{len(sorted_books)} 本**（商店已购书 {len(eboks)} 本 / 个人文档 {len(pdocs)} 本 / 词典及其他 {len(dicts)} 本）",
        f"- 本地已下载：**{sum(1 for b in sorted_books if b['downloaded_locally'])} 本**，仅云端记录：**{sum(1 for b in sorted_books if not b['downloaded_locally'])} 本**",
        f"- 收藏夹数：**{len(col_to_book_ids)} 个**",
        "",
        "## 一、商店已购书籍（EBOK）",
        "",
        "| 书名 | 作者 | 状态 | 进度 | 高亮/笔记(数据库含正文) | 购买日期 | ASIN |",
        "| --- | --- | --- | ---: | ---: | --- | --- |",
    ]
    for b in eboks:
        anns = ann_by_bid.get(b["book_id"], [])
        hl = sum(1 for a in anns if a["type"] == "highlight")
        nt = sum(1 for a in anns if a["type"] == "note")
        tx = sum(1 for a in anns if a["has_text"])
        st_str = "已下载" if b["downloaded_locally"] else "未下载"
        pdate = b["purchase_date"][:10] if b["purchase_date"] else ""
        md_lines.append(
            f"| {b['title'].replace('|', '\\|')} | {b['author'].replace('|', '\\|')} | {st_str} | "
            f"{b['progress_pct']}% | {hl}/{nt} ({tx}) | {pdate} | `{b['asin']}` |"
        )

    md_lines.extend(["", "## 二、收藏夹分类", ""])
    for cname, bids in sorted(col_to_book_ids.items(), key=lambda kv: -len(kv[1])):
        md_lines.append(f"### {cname}（{len(bids)} 本）")
        for bid in bids:
            b = books.get(bid)
            if b:
                st_str = "已下载" if b["downloaded_locally"] else "未下载"
                md_lines.append(f"- {b['title']}" + (f" — {b['author']}" if b["author"] else "") + f" `[{st_str}]`")
        md_lines.append("")

    (out_dir / "books_catalog.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # 3. notes_all.csv & notes_all.json
    with (out_dir / "notes_all.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "书名", "作者", "ASIN", "本地已下载", "类型", "颜色",
                "起始位置", "结束位置", "内容正文", "创建时间", "修改时间", "数据来源",
            ],
        )
        w.writeheader()
        for a in annotations:
            w.writerow(
                {
                    "书名": a["title"],
                    "作者": a["author"],
                    "ASIN": a["asin"],
                    "本地已下载": "是" if a["downloaded_locally"] else "否",
                    "类型": a["type"],
                    "颜色": a["color"],
                    "起始位置": a["start_pos"],
                    "结束位置": a["end_pos"],
                    "内容正文": a["text"],
                    "创建时间": a["created_time"],
                    "修改时间": a["modified_time"],
                    "数据来源": a["source"],
                }
            )

    (out_dir / "notes_all.json").write_text(
        json.dumps(annotations, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 4. Per-book Markdown under <out_dir>/notes/
    notes_dir = out_dir / "notes"
    notes_dir.mkdir(parents=True, exist_ok=True)
    pending_downloaded: list[tuple[int, int, str, str, str]] = []
    pending_cloud: list[tuple[int, int, str, str, str]] = []
    full_text_books: list[tuple[int, str, str, str]] = []

    for bid, anns in sorted(ann_by_bid.items(), key=lambda kv: -len(kv[1])):
        anns_sorted = sorted(anns, key=lambda x: (x["start_pos"] if x["start_pos"] is not None else 10**12, x["type"]))
        title = anns_sorted[0]["title"]
        author = anns_sorted[0]["author"]
        asin = anns_sorted[0]["asin"]
        dl = anns_sorted[0]["downloaded_locally"]
        hl_cnt = sum(1 for a in anns_sorted if a["type"] == "highlight")
        nt_cnt = sum(1 for a in anns_sorted if a["type"] == "note")
        bm_cnt = sum(1 for a in anns_sorted if a["type"] == "bookmark")
        txt_cnt = sum(1 for a in anns_sorted if a["has_text"])
        missing_txt = (hl_cnt + nt_cnt) - txt_cnt

        fname = f"{safe_filename(title)}__{asin}.md"
        lines = [
            f"# {title}",
            "",
            f"- **作者**：{author or '未知'}",
            f"- **ASIN / BookID**：`{asin}` (`{bid}`)",
            f"- **本地已下载**：{'是' if dl else '否（仅云端记录）'}",
            f"- **统计**：高亮 {hl_cnt} 条 / 笔记 {nt_cnt} 条 / 书签 {bm_cnt} 条（数据库含完整正文 {txt_cnt} 条）",
            "",
        ]
        if missing_txt > 0:
            if dl:
                lines.append(
                    f"> **提示**：本书有 **{missing_txt} 条**高亮在 SQLite 中仅保存位置偏移。"
                    f"运行 `kindle-ios-rescue dump-notebook` 或 `kindle-ios-rescue auto` 即可无损补全全部正文。\n"
                )
                pending_downloaded.append((missing_txt, hl_cnt + nt_cnt, title, author, asin))
            else:
                lines.append(
                    f"> **说明**：本书有 {missing_txt} 条高亮仅存位置偏移，且未下载到本地，以下保留原始位置与颜色记录。\n"
                )
                pending_cloud.append((missing_txt, hl_cnt + nt_cnt, title, author, asin))
        elif txt_cnt > 0:
            full_text_books.append((txt_cnt, title, author, asin))

        lines.append("## 标注与笔记明细\n")
        for idx, a in enumerate(anns_sorted, 1):
            t_label = {"highlight": "高亮", "note": "笔记", "bookmark": "书签"}.get(a["type"], a["type"])
            pos_str = f"{a['start_pos']}" + (
                f"–{a['end_pos']}" if a["end_pos"] and a["end_pos"] != a["start_pos"] else ""
            )
            meta_parts = [f"类型: {t_label}", f"位置: `{pos_str}`"]
            if a["color"]:
                meta_parts.append(f"颜色: {a['color']}")
            if a["created_time"]:
                meta_parts.append(f"时间: {a['created_time']}")
            lines.append(f"### {idx}. {' | '.join(meta_parts)}\n")
            if a["text"]:
                for pline in a["text"].splitlines():
                    lines.append(f"> {pline}")
            else:
                lines.append("_（仅保存位置偏移，请通过无障碍树直采或自动翻页补全原文）_")
            lines.append("")
        (notes_dir / fname).write_text("\n".join(lines), encoding="utf-8")

    # 5. Summary
    print(f"书单导出完成：{len(books)} 本（商店书 {len(eboks)} / 个人文档 {len(pdocs)} / 其他 {len(dicts)}）")
    print(
        f"标注导出完成：共 {len(annotations)} 条 "
        f"(高亮 {sum(1 for a in annotations if a['type']=='highlight')}, "
        f"笔记 {sum(1 for a in annotations if a['type']=='note')}, "
        f"书签 {sum(1 for a in annotations if a['type']=='bookmark')}, "
        f"数据库自带完整正文 {sum(1 for a in annotations if a['has_text'])} 条)"
    )
    print(
        f"书目状态：数据库已完整 {len(full_text_books)} 本 | "
        f"待无损补全（已下载本地）{len(pending_downloaded)} 本 | "
        f"仅云端位置记录 {len(pending_cloud)} 本"
    )
    print(f"输出目录：{out_dir}")
