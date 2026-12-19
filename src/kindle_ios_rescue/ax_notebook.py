"""Lossless Kindle iOS Notebook extractor via native iOS AccessibilityAudit (zero OCR, no 10% limit)."""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

from pymobiledevice3.remote.rsd_tunnel import PreferredRsdTunnel
from pymobiledevice3.services.accessibilityaudit import (
    AXAuditInspectorFocus_v1,
    AccessibilityAudit,
    Direction,
    deserialize_object,
)

from .db_export import safe_filename
from .device import resolve_udid

SKIP_EXACT = {
    # Chinese UI
    "注释, 标题",
    "导出笔记本, 按钮",
    "关闭笔记本, 按钮",
    "筛选条件, 按钮, 标题",
    "全部, 按钮",
    # English UI
    "Notes, Heading",
    "Export Notebook, Button",
    "Close Notebook, Button",
    "Filter, Button, Heading",
    "All, Button",
}

HIGHLIGHT_RE_ZH = re.compile(
    r"^注释\s+(\d+)\.\s+(.+?)\.\s*((?:位置|页码|第)\s*[^.。]+)?\.?\s*(.*)$",
    re.DOTALL,
)
HIGHLIGHT_RE_EN = re.compile(
    r"^(?:Annotation|Note)\s+(\d+)\.\s+(.+?)\.\s*((?:Location|Page)\s*[^.]+)?\.?\s*(.*)$",
    re.DOTALL | re.IGNORECASE,
)

NOTE_PLACEHOLDER_RE = re.compile(
    r"^(?:注释\s+\d+\.\s+为\s*注释\s*\d+\s*添加备注|(?:Annotation|Note)\s+\d+\.\s+Add\s+note)",
    re.IGNORECASE,
)
FAV_RE = re.compile(r"^(?:注释|Annotation|Note)\s+\d+\.\s+(?:收藏|Favorite),", re.IGNORECASE)
OVERFLOW_RE = re.compile(
    r"^(?:针对\s*注释\s*\d+\s*的注释操作|Annotation actions for)",
    re.IGNORECASE,
)


def match_highlight(txt: str):
    return HIGHLIGHT_RE_ZH.match(txt) or HIGHLIGHT_RE_EN.match(txt)


async def next_focus(
    svc: AccessibilityAudit,
    direction: Direction,
    timeout: float = 2.0,
) -> AXAuditInspectorFocus_v1 | None:
    await svc.move_focus(direction)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        rem = deadline - loop.time()
        if rem <= 0:
            return None
        try:
            name, args = await asyncio.wait_for(svc._event_queue.get(), timeout=rem)
        except asyncio.TimeoutError:
            return None
        if name != "hostInspectorCurrentElementChanged:":
            continue
        payload = svc._extract_event_payload(args)
        if payload is None:
            continue
        data = deserialize_object(payload)
        if isinstance(data, list):
            if not data:
                continue
            data = data[0]
        if isinstance(data, AXAuditInspectorFocus_v1):
            return data


def render_notebook_markdown(book_name: str, asin: str, items: list[dict]) -> tuple[str, int, int]:
    """Convert raw AccessibilityAudit items into deduplicated, sorted Markdown."""
    entries: list[dict] = []
    cur_section = ""
    seen_entry_nums: set[str] = set()
    body_by_num: dict[str, str] = {}
    notes_by_num: dict[str, list[str]] = {}
    seen_sections: set[str] = set()

    for rec in items:
        txt = (rec.get("spoken_description") or rec.get("caption") or "").strip()
        if not txt or txt in SKIP_EXACT:
            continue
        if FAV_RE.match(txt) or OVERFLOW_RE.match(txt) or NOTE_PLACEHOLDER_RE.match(txt):
            continue

        # Chapter / section heading (ZH or EN)
        if (txt.endswith(", 标题") or txt.endswith(", Heading")) and not re.match(
            r"^(?:注释|Annotation|Note)\s+\d+", txt, re.IGNORECASE
        ):
            sec = re.sub(r",\s*(?:标题|Heading)$", "", txt).strip()
            if sec and sec not in ("注释", "筛选条件", "Notes", "Filter") and sec not in seen_sections:
                seen_sections.add(sec)
                cur_section = sec
                entries.append({"kind": "section", "text": sec})
            continue

        m = match_highlight(txt)
        if m:
            num, kind_str, loc_str, body = (
                m.group(1),
                m.group(2).strip(),
                (m.group(3) or "").strip(),
                m.group(4).strip(),
            )
            cleaned_body = re.sub(r",\s*(?:静态文本|Static Text)$", "", body).strip()
            if num in seen_entry_nums:
                prev_body = body_by_num.get(num, "")
                if cleaned_body and cleaned_body != prev_body and cleaned_body not in notes_by_num.get(num, []):
                    notes_by_num.setdefault(num, []).append(cleaned_body)
                continue
            seen_entry_nums.add(num)
            body_by_num[num] = cleaned_body
            entries.append(
                {
                    "kind": "item",
                    "num": num,
                    "label": kind_str,
                    "location": loc_str,
                    "body": cleaned_body,
                    "section": cur_section,
                }
            )
            continue

        m2 = re.match(r"^(?:注释|Annotation|Note)\s+(\d+)\.\s*(.*)$", txt, re.DOTALL | re.IGNORECASE)
        if m2:
            num = m2.group(1)
            rest = re.sub(r",\s*(?:静态文本|Static Text)$", "", m2.group(2)).strip()
            if (
                rest
                and not re.match(r"^(?:收藏|Favorite)", rest, re.IGNORECASE)
                and rest != body_by_num.get(num, "")
                and rest not in notes_by_num.get(num, [])
            ):
                notes_by_num.setdefault(num, []).append(rest)

    # Sort entries by highlight number if out-of-order (e.g. after --merge / --reverse)
    item_nums = [int(e["num"]) for e in entries if e["kind"] == "item"]
    if item_nums != sorted(item_nums) and item_nums:
        ordered: list[dict] = []
        pending_sec: list[dict] = []
        grouped: dict[int, list[dict]] = {}
        for e in entries:
            if e["kind"] == "section":
                pending_sec.append(e)
            else:
                n = int(e["num"])
                grouped.setdefault(n, []).extend(pending_sec)
                pending_sec = []
                grouped[n].append(e)
        for k in sorted(grouped):
            ordered.extend(grouped[k])
        ordered.extend(pending_sec)
        entries = ordered

    item_count = sum(1 for e in entries if e["kind"] == "item")
    note_count = sum(len(v) for v in notes_by_num.values())

    lines = [f"# {book_name}", ""]
    if asin:
        lines.append(f"- **ASIN**：`{asin}`")
    lines.append("- **提取方式**：iOS 原生无障碍树直采（100% 完整原始文本，无 10% 导出限制，零 OCR）")
    lines.append(f"- **提取条目数**：**{item_count} 条**（附带备注 {note_count} 条）")
    lines.append("")

    for e in entries:
        if e["kind"] == "section":
            lines.extend(["", f"## {e['text']}", ""])
        else:
            num = e["num"]
            hdr = f"### {num}. {e['label']}"
            if e["location"]:
                hdr += f" | {e['location']}"
            lines.append(hdr)
            lines.append("")
            if e["body"]:
                for bl in e["body"].splitlines():
                    lines.append(f"> {bl}")
            for extra in notes_by_num.get(num, []):
                lines.append("")
                lines.append(f"**个人笔记**：{extra}")
            lines.append("")

    return "\n".join(lines).strip() + "\n", item_count, note_count


async def dump_foreground_notebook(
    book_name: str,
    out_dir: Path,
    asin: str = "",
    udid: str | None = None,
    limit: int = 0,
    merge: bool = False,
    reverse: bool = False,
) -> tuple[Path, int, int]:
    """Stream and extract highlights from the currently open Kindle iOS Notebook view."""
    serial = resolve_udid(udid)
    raw_dir = out_dir / "ax_exported"
    md_dir = out_dir / "notes_full_markdown"
    raw_dir.mkdir(parents=True, exist_ok=True)
    md_dir.mkdir(parents=True, exist_ok=True)

    fname = safe_filename(book_name) + (f"__{asin}" if asin else "")
    out_json = raw_dir / f"{fname}.raw.json"

    t0 = time.time()
    existing_items: list[dict] = []
    if merge and out_json.exists():
        existing_items = json.loads(out_json.read_text(encoding="utf-8"))
        print(f"合并模式：已加载原有 {len(existing_items)} 条原始无障碍节点。", flush=True)

    items: list[dict] = []
    seen_sigs: set[tuple[str, str]] = set()
    first_signature: tuple[str, str] | None = None
    repeat_streak = 0
    highlight_count = 0
    step_dir = Direction.Previous if reverse else Direction.Next

    async with PreferredRsdTunnel(serial=serial) as rsd:
        async with AccessibilityAudit(rsd) as svc:
            await svc.set_app_monitoring_enabled(True)
            await svc.set_monitored_event_type()

            start_dir = Direction.Last if reverse else (Direction.First if not merge else Direction.Next)
            focus = await next_focus(svc, start_dir, timeout=3.0)
            if focus is None:
                focus = await next_focus(svc, step_dir, timeout=3.0)

            step = 0
            timeouts = 0
            while True:
                if focus is None:
                    timeouts += 1
                    if timeouts >= 6:
                        print("已停止：连续 6 次超时。", flush=True)
                        break
                    focus = await next_focus(svc, step_dir, timeout=2.0)
                    continue
                timeouts = 0
                step += 1

                pid = focus.platform_identifier
                cap = focus.caption or ""
                spoken = focus.spoken_description or ""
                txt = (spoken or cap).strip()
                sig = (pid, txt)

                if first_signature is None:
                    first_signature = sig

                if step > 10 and (sig == first_signature or txt in ("注释, 标题", "Notes, Heading")):
                    print(f"已回卷到顶部 ('{txt}')，共 {step} 步，采集完成！", flush=True)
                    break

                if sig in seen_sigs:
                    repeat_streak += 1
                    if repeat_streak >= 10:
                        print(f"已停止：连续 {repeat_streak} 次重复节点（step {step}）。", flush=True)
                        break
                else:
                    repeat_streak = 0
                    seen_sigs.add(sig)
                    items.append(
                        {
                            "step": step,
                            "platform_identifier": pid,
                            "caption": cap,
                            "spoken_description": spoken,
                        }
                    )
                    if match_highlight(txt) and not FAV_RE.match(txt) and not NOTE_PLACEHOLDER_RE.match(txt):
                        highlight_count += 1
                        if highlight_count <= 5 or highlight_count % 25 == 0:
                            print(
                                f"  [高亮 #{highlight_count:>4}] ({time.time()-t0:5.1f}s) {txt[:90]}",
                                flush=True,
                            )

                if limit > 0 and len(items) >= limit:
                    print(f"达到上限 limit={limit}，停止采集。", flush=True)
                    break

                focus = await next_focus(svc, step_dir, timeout=2.0)

    if reverse:
        items.reverse()
    combined = existing_items + items if merge else items
    out_json.write_text(json.dumps(combined, ensure_ascii=False, indent=2), encoding="utf-8")

    md_text, item_count, note_count = render_notebook_markdown(book_name, asin, combined)
    out_md = md_dir / f"{fname}.md"
    out_md.write_text(md_text, encoding="utf-8")

    print(
        f"\n完成！{book_name}：共 {item_count} 条高亮/条目、{note_count} 条附带备注（耗时 {time.time()-t0:.1f}s）",
        flush=True,
    )
    print(f"Markdown 输出：{out_md}", flush=True)
    return out_md, item_count, note_count
