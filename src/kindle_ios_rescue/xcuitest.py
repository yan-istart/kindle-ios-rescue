"""Xcode XCUITest driver for KindleGrabber (build-for-testing, test-without-building, dynamic signing)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .device import find_apple_dev_teams, locate_xcode_project, resolve_udid


def resolve_team_id(team_id: str | None) -> str:
    if team_id:
        return team_id
    teams = find_apple_dev_teams()
    if len(teams) == 1:
        tid, cname = teams[0]
        print(f"自动选用签名团队 Team ID: {tid} ({cname})", flush=True)
        return tid
    if len(teams) > 1:
        opts = ", ".join(f"{t} ({c})" for t, c in teams)
        raise RuntimeError(f"检测到多个 Apple Development 签名团队：{opts}。请通过 --team-id 指定。")
    raise RuntimeError(
        "未找到 Apple Development 签名证书。请先在 Xcode -> Settings -> Accounts 登录任意免费 Apple ID，"
        "然后通过 `kindle-ios-rescue doctor` 查看你的 Team ID 并传入 `--team-id`。"
    )


def build_for_testing(
    udid: str | None = None,
    team_id: str | None = None,
    bundle_id: str = "org.example.kindlegrabhost",
    xcode_project: Path | None = None,
) -> Path:
    """Pre-build KindleGrabber once for fast subsequent test-without-building invocations."""
    serial = resolve_udid(udid)
    tid = resolve_team_id(team_id)
    proj = xcode_project or locate_xcode_project()
    cmd = [
        "xcodebuild",
        "build-for-testing",
        "-project",
        str(proj),
        "-scheme",
        "KindleGrabber",
        "-destination",
        f"platform=iOS,id={serial}",
        "-allowProvisioningUpdates",
        f"DEVELOPMENT_TEAM={tid}",
        f"KINDLE_BUNDLE_PREFIX={bundle_id}",
    ]
    print("正在预编译 KindleGrabber XCUITest 工程（只需一次）...", flush=True)
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        tail = "\n".join((p.stdout + "\n" + p.stderr).splitlines()[-30:])
        raise RuntimeError(f"xcodebuild build-for-testing 失败 (exit={p.returncode}):\n{tail}")
    print("预编译成功！", flush=True)
    return proj


def run_xcuitest(
    test_name: str,
    extra_env: dict[str, str] | None = None,
    udid: str | None = None,
    xcode_project: Path | None = None,
    log_path: Path | None = None,
    stream: bool = False,
) -> tuple[int, str]:
    """Run a single KindleGrabUITests method via `xcodebuild test-without-building`."""
    serial = resolve_udid(udid)
    proj = xcode_project or locate_xcode_project()
    env = os.environ.copy()
    for k, v in (extra_env or {}).items():
        env[f"TEST_RUNNER_{k}"] = str(v)

    cmd = [
        "xcodebuild",
        "test-without-building",
        "-project",
        str(proj),
        "-scheme",
        "KindleGrabber",
        "-destination",
        f"platform=iOS,id={serial}",
        f"-only-testing:KindleGrabUITests/KindleGrabUITests/{test_name}",
    ]

    if not stream:
        p = subprocess.run(cmd, env=env, capture_output=True, text=True)
        full_out = p.stdout + "\n" + p.stderr
        if log_path:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(full_out, encoding="utf-8")
        return p.returncode, full_out

    lines: list[str] = []
    lf = None
    if log_path:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        lf = log_path.open("w", encoding="utf-8")
    try:
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        assert proc.stdout is not None
        for ln in proc.stdout:
            lines.append(ln)
            if lf:
                lf.write(ln)
            if any(tok in ln for tok in ("KINDLE_PROGRESS:", "KINDLE_STATUS:", "KINDLE_OPEN_", "TEST SUCCEEDED", "TEST FAILED")):
                print(" ", ln.rstrip(), flush=True)
        rc = proc.wait()
    finally:
        if lf:
            lf.close()
    return rc, "".join(lines)
