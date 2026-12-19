"""Filtered Kindle-only iPhone USB backup and Manifest.db sandbox unpacker."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import sqlite3
import sys
from pathlib import Path

from pymobiledevice3.lockdown import create_using_usbmux
from pymobiledevice3.services.installation_proxy import InstallationProxyService
from pymobiledevice3.services.mobilebackup2 import BackupFile, Mobilebackup2Service

from .device import resolve_udid

KINDLE_BUNDLE_ID = "com.amazon.Lassen"


async def discover_kindle_tokens(ld) -> list[str]:
    """Discover Kindle container & app group UUIDs dynamically so no device-specific IDs are hardcoded."""
    tokens = [KINDLE_BUNDLE_ID, f"group.{KINDLE_BUNDLE_ID}", "kindle", "lassen"]
    try:
        inst = InstallationProxyService(ld)
        apps = await inst.get_apps(application_type="User", bundle_identifiers=[KINDLE_BUNDLE_ID])
        app = apps.get(KINDLE_BUNDLE_ID) if isinstance(apps, dict) else None
        if isinstance(app, dict):
            container = app.get("Container") or ""
            if container:
                tokens.append(Path(container).name)
            groups = app.get("GroupContainers") or {}
            if isinstance(groups, dict):
                for gid, gpath in groups.items():
                    tokens.append(str(gid))
                    if gpath:
                        tokens.append(Path(str(gpath)).name)
    except Exception as e:
        print(f"[WARN] 无法查询 Kindle 容器 UUID（将使用默认包名过滤）: {e}", flush=True)
    # Deduplicate preserving order
    seen: set[str] = set()
    uniq: list[str] = []
    for t in tokens:
        if t and t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq


async def run_filtered_backup(out_dir: Path, udid: str | None = None, verbose: bool = False) -> Path:
    """Back up ONLY the Kindle iOS app sandbox over USB, skipping photos and other apps."""
    if verbose:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            stream=sys.stdout,
        )

    serial = resolve_udid(udid)
    backup_dir = out_dir / "backup"
    backup_dir.mkdir(parents=True, exist_ok=True)

    print(f"正在通过 USB 连接 iPhone ({serial})...", flush=True)
    ld = await create_using_usbmux(serial=serial, connection_type="USB")
    tokens = await discover_kindle_tokens(ld)
    pattern = re.compile("(" + "|".join(re.escape(t) for t in tokens) + ")", re.IGNORECASE)
    print(f"过滤匹配关键字: {', '.join(tokens)}", flush=True)

    svc = Mobilebackup2Service(ld)
    will_encrypt = await svc.get_will_encrypt()
    print(f"连接成功！设备备份加密状态 WillEncrypt={will_encrypt}", flush=True)
    if will_encrypt:
        print(
            "[WARN] 你的 iPhone 开启了「加密本地备份」，后续解包 Manifest.db 时需要未加密备份。"
            "建议先在 Finder 中暂时取消勾选「加密本地备份」再重试。",
            flush=True,
        )

    kept_count = 0
    total_seen = 0
    last_pct = -1

    def filter_cb(bf: BackupFile) -> bool:
        nonlocal kept_count, total_seen
        total_seen += 1
        candidates = []
        if bf.device_name:
            candidates.append(bf.device_name)
        if bf.domain and bf.relative_path:
            candidates.append(f"{bf.domain}/{bf.relative_path}")
        keep = any(pattern.search(c) for c in candidates)
        if keep:
            kept_count += 1
            if kept_count <= 25 or kept_count % 50 == 0:
                print(f"  [KEEP #{kept_count}] {candidates[0] if candidates else bf}", flush=True)
        return keep

    def progress_cb(pct: float) -> None:
        nonlocal last_pct
        ipct = int(pct)
        if ipct != last_pct and (ipct % 5 == 0 or ipct == 100):
            last_pct = ipct
            print(f"[进度] {pct:.1f}% (扫描={total_seen}, 保留 Kindle 文件={kept_count})", flush=True)

    print(f"开始仅备份 Kindle 数据到: {backup_dir}", flush=True)
    print("如果 iPhone 屏幕弹出锁屏密码确认提示，请在手机上输入密码。", flush=True)
    await svc.backup(
        full=True,
        backup_directory=backup_dir,
        progress_callback=progress_cb,
        filter_callback=filter_cb,
        unback=False,
        patch_manifest=False,
    )
    print(f"备份完成！共扫描 {total_seen} 个条目，保留 Kindle 文件 {kept_count} 个。", flush=True)
    return backup_dir / serial


def unpack_kindle_sandbox(out_dir: Path, udid: str | None = None) -> Path:
    """Unpack Kindle domains from Manifest.db into <out_dir>/extracted_sandbox/."""
    backup_root = out_dir / "backup"
    if not backup_root.exists():
        raise FileNotFoundError(f"找不到备份目录：{backup_root}，请先运行 `kindle-ios-rescue backup`。")

    # Find Manifest.db under backup/<udid>/Manifest.db or backup/Manifest.db
    manifest_candidates: list[Path] = []
    if udid and (backup_root / udid / "Manifest.db").exists():
        manifest_candidates.append(backup_root / udid / "Manifest.db")
    else:
        manifest_candidates.extend(sorted(backup_root.glob("*/Manifest.db")))
        if (backup_root / "Manifest.db").exists():
            manifest_candidates.append(backup_root / "Manifest.db")

    if not manifest_candidates:
        raise FileNotFoundError(f"在 {backup_root} 下未找到 Manifest.db。")

    manifest_db = manifest_candidates[0]
    snap_dir = manifest_db.parent
    extract_root = out_dir / "extracted_sandbox"
    extract_root.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(manifest_db)
    rows = conn.execute(
        """
        SELECT fileID, domain, relativePath, flags
        FROM Files
        WHERE domain LIKE '%Lassen%' OR domain LIKE '%kindle%' OR relativePath LIKE '%Lassen%'
        """
    ).fetchall()

    copied = 0
    missing = 0
    for file_id, domain, rel_path, flags in rows:
        if not rel_path:
            continue
        dest = extract_root / domain / rel_path
        if flags == 2:
            dest.mkdir(parents=True, exist_ok=True)
            continue
        src = snap_dir / file_id[:2] / file_id
        if not src.exists():
            src = snap_dir / file_id
        if src.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            copied += 1
        else:
            missing += 1

    print(
        f"解包完成！已还原 {copied} 个 Kindle 沙盒文件到 {extract_root}（跳过缺失 {missing} 个）。",
        flush=True,
    )
    return extract_root / f"AppDomain-{KINDLE_BUNDLE_ID}"
