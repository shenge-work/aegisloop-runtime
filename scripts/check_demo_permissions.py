#!/usr/bin/env python3
"""只读探测 macOS 屏幕录制 / 麦克风 / 终端自动化三类权限。

不调用会弹出授权窗口的请求接口，不绕过系统弹窗；读不到状态时如实标注 unknown。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from demo.recorder.permissions import check_permissions  # noqa: E402


def main() -> int:
    reports = check_permissions()
    print("==== 授权探测（只读，未触发系统弹窗）====")
    missing = False
    for report in reports:
        flag = "✓" if report.ok else "✗"
        print(f"{flag} {report.name}: {report.status.value} — {report.detail}")
        if not report.ok:
            missing = True
            print(f"  → {report.guidance}")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
