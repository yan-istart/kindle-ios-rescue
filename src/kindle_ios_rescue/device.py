"""USB iPhone discovery, environment checks, and Xcode signing team detection."""

from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from pymobiledevice3 import usbmux
from pymobiledevice3.lockdown import create_using_usbmux


@dataclass
class DeviceInfo:
    udid: str
    name: str
    product_type: str
    ios_version: str
    developer_mode: bool | None


def list_usb_udids() -> list[str]:
    """Return UDIDs of all USB-connected iOS devices."""
    devices = usbmux.list_devices()
    return [d.serial for d in devices if getattr(d, "connection_type", "USB") == "USB"]


def resolve_udid(udid: str | None) -> str:
    """Resolve an explicit UDID or auto-select the single connected USB iPhone."""
    if udid:
        return udid
    udids = list_usb_udids()
    if not udids:
        raise RuntimeError(
            "未检测到 USB 连接的 iPhone。请通过数据线连接手机并点击「信任此电脑」，或通过 --udid 指定设备。"
        )
    if len(udids) > 1:
        raise RuntimeError(
            f"检测到多台 USB iOS 设备：{', '.join(udids)}。请使用 --udid 指定目标设备。"
        )
    return udids[0]


async def inspect_device(udid: str | None = None) -> DeviceInfo:
    serial = resolve_udid(udid)
    ld = await create_using_usbmux(serial=serial, connection_type="USB")
    vals = ld.all_values or {}
    dev_mode: bool | None = None
    try:
        dev_mode = bool(ld.developer_mode_status)
    except Exception:
        dev_mode = None
    return DeviceInfo(
        udid=serial,
        name=str(vals.get("DeviceName", "iPhone")),
        product_type=str(vals.get("ProductType", "Unknown")),
        ios_version=str(vals.get("ProductVersion", "Unknown")),
        developer_mode=dev_mode,
    )


def find_apple_dev_teams() -> list[tuple[str, str]]:
    """Discover installed Apple Development code-signing identities (team_id, common_name)."""
    if not shutil.which("security"):
        return []
    p = subprocess.run(
        ["security", "find-identity", "-v", "-p", "codesigning"],
        capture_output=True,
        text=True,
    )
    teams: list[tuple[str, str]] = []
    seen: set[str] = set()
    for line in p.stdout.splitlines():
        if "Apple Development:" not in line:
            continue
        m_name = re.search(r'"([^"]+)"', line)
        if not m_name:
            continue
        cname = m_name.group(1)
        # Extract OU (Team ID) from certificate subject
        p2 = subprocess.run(
            ["security", "find-certificate", "-c", cname, "-p"],
            capture_output=True,
            text=True,
        )
        if p2.returncode != 0 or not p2.stdout.strip():
            continue
        p3 = subprocess.run(
            ["openssl", "x509", "-noout", "-subject"],
            input=p2.stdout,
            capture_output=True,
            text=True,
        )
        m_ou = re.search(r"OU\s*=\s*([A-Z0-9]{10})", p3.stdout)
        if m_ou:
            tid = m_ou.group(1)
            if tid not in seen:
                seen.add(tid)
                teams.append((tid, cname))
    return teams


def locate_xcode_project() -> Path:
    """Locate the bundled KindleGrabber.xcodeproj in source tree or installed wheel data."""
    # 1. Editable / repo checkout: <repo>/xcode/KindleGrabber/KindleGrabber.xcodeproj
    pkg_dir = Path(__file__).resolve().parent
    for base in (pkg_dir.parent.parent, pkg_dir.parent.parent.parent, Path.cwd()):
        cand = base / "xcode" / "KindleGrabber" / "KindleGrabber.xcodeproj"
        if cand.exists():
            return cand
    # 2. Installed via wheel shared-data: <sys.prefix>/share/kindle-ios-rescue/xcode/...
    import sys

    cand2 = Path(sys.prefix) / "share" / "kindle-ios-rescue" / "xcode" / "KindleGrabber" / "KindleGrabber.xcodeproj"
    if cand2.exists():
        return cand2
    raise FileNotFoundError(
        "找不到内置的 KindleGrabber.xcodeproj。请在仓库根目录运行，或通过 --xcode-project 手动指定路径。"
    )


def run_doctor(udid: str | None = None) -> int:
    """Print environment readiness report for USB device, Developer Mode, and Xcode signing."""
    print("=== kindle-ios-rescue 环境检查 (doctor) ===")
    ok = True

    # 1. USB iPhone
    try:
        info = asyncio.run(inspect_device(udid))
        print(f"[OK] USB iPhone: {info.name} ({info.product_type}, iOS {info.ios_version})")
        print(f"     UDID: {info.udid}")
        if info.developer_mode is True:
            print("[OK] iPhone 开发者模式 (Developer Mode): 已开启")
        elif info.developer_mode is False:
            print("[WARN] iPhone 开发者模式未开启（dump-notebook / dump-pages / auto 需要开启：设置 -> 隐私与安全性 -> 开发者模式）")
        else:
            print("[INFO] 无法读取开发者模式状态（如未开启请到 设置 -> 隐私与安全性 -> 开发者模式 中开启）")
    except Exception as e:
        ok = False
        print(f"[FAIL] USB iPhone 检测失败: {e}")

    # 2. Xcode
    xc = shutil.which("xcodebuild")
    if xc:
        ver = subprocess.run(["xcodebuild", "-version"], capture_output=True, text=True).stdout.strip().splitlines()
        print(f"[OK] Xcode: {' / '.join(ver) if ver else xc}")
    else:
        print("[WARN] 未检测到 xcodebuild（仅做 backup / export-db / dump-notebook 不需要 Xcode；全自动 auto / dump-pages 需要安装 Xcode）")

    # 3. Signing teams
    teams = find_apple_dev_teams()
    if teams:
        print("[OK] 检测到可用的 Apple Development 签名证书：")
        for tid, cname in teams:
            print(f"     --team-id {tid}  ({cname})")
    else:
        print("[INFO] 未在钥匙串中找到 Apple Development 证书（使用 auto / dump-pages 前请在 Xcode -> Settings -> Accounts 登录任意免费 Apple ID）")

    # 4. Bundled Xcode project
    try:
        proj = locate_xcode_project()
        print(f"[OK] KindleGrabber 工程路径: {proj}")
    except Exception as e:
        print(f"[WARN] {e}")

    return 0 if ok else 1
