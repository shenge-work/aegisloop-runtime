"""macOS 录屏相关权限的只读探测。

覆盖三类：屏幕录制、麦克风、终端自动化（Apple Events）。探测只调用系统的
预检/状态读取接口，**不**调用会弹出授权窗口的请求接口（不触发、不绕过）。
读不到状态时如实返回 ``unknown``，不猜「已授权」。
"""

from __future__ import annotations

import ctypes
import platform
import sqlite3
import subprocess
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any


class Status(StrEnum):
    AUTHORIZED = "authorized"
    DENIED = "denied"
    NOT_DETERMINED = "not-determined"
    RESTRICTED = "restricted"
    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"


@dataclass(slots=True)
class PermissionReport:
    name: str
    status: Status
    detail: str
    guidance: str

    @property
    def ok(self) -> bool:
        return self.status == Status.AUTHORIZED


_SCREEN_GUIDANCE = "系统设置 → 隐私与安全性 → 屏幕录制；允许后需重启负责录制的终端/应用。"
_MIC_GUIDANCE = "系统设置 → 隐私与安全性 → 麦克风；勾选负责录制的终端/应用。"
_AUTO_GUIDANCE = "系统设置 → 隐私与安全性 → 自动化；首次向其他应用发送 Apple Event 时系统会弹窗。"


def _is_darwin() -> bool:
    return platform.system() == "Darwin"


def _report(name: str, status: Status, detail: str, guidance: str) -> PermissionReport:
    return PermissionReport(name=name, status=status, detail=detail, guidance=guidance)


def _screen_capture() -> PermissionReport:
    if not _is_darwin():
        return _report("屏幕录制", Status.UNSUPPORTED, "非 macOS 环境", _SCREEN_GUIDANCE)
    try:
        core_graphics = ctypes.CDLL(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
        )
        preflight = core_graphics.CGPreflightScreenCaptureAccess
        preflight.restype = ctypes.c_bool
        allowed = bool(preflight())
    except (AttributeError, OSError) as exc:
        return _report("屏幕录制", Status.UNKNOWN, f"预检接口不可用：{exc}", _SCREEN_GUIDANCE)
    if allowed:
        return _report(
            "屏幕录制",
            Status.AUTHORIZED,
            "CGPreflightScreenCaptureAccess 返回已授权",
            _SCREEN_GUIDANCE,
        )
    return _report(
        "屏幕录制",
        Status.DENIED,
        "预检返回未授权（或尚未弹窗授权）",
        _SCREEN_GUIDANCE,
    )


def _objc_class(name: str) -> Any:
    objc = ctypes.CDLL("libobjc.A.dylib")
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    return objc.objc_getClass(name.encode())


def _selector(name: str) -> Any:
    objc = ctypes.CDLL("libobjc.A.dylib")
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    return objc.sel_registerName(name.encode())


def _ns_string(text: str) -> Any:
    objc = ctypes.CDLL("libobjc.A.dylib")
    send = objc.objc_msgSend
    send.restype = ctypes.c_void_p
    send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p]
    nsstring = _objc_class("NSString")
    return send(nsstring, _selector("stringWithUTF8String:"), text.encode())


def _microphone() -> PermissionReport:
    if not _is_darwin():
        return _report("麦克风", Status.UNSUPPORTED, "非 macOS 环境", _MIC_GUIDANCE)
    try:
        objc = ctypes.CDLL("libobjc.A.dylib")
        send = objc.objc_msgSend
        send.restype = ctypes.c_int
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        device = _objc_class("AVCaptureDevice")
        media_type = _ns_string("AVMediaTypeAudio")
        # AVAuthorizationStatus: 0 未判定 1 受限制 2 拒绝 3 已授权
        raw = int(send(device, _selector("authorizationStatusForMediaType:"), media_type))
    except (AttributeError, OSError) as exc:
        return _report(
            "麦克风", Status.UNKNOWN, f"AVFoundation 状态读取不可用：{exc}", _MIC_GUIDANCE
        )
    mapping = {
        0: Status.NOT_DETERMINED,
        1: Status.RESTRICTED,
        2: Status.DENIED,
        3: Status.AUTHORIZED,
    }
    detail_map = {
        0: "尚未向系统请求过麦克风权限",
        1: "受系统配置限制",
        2: "已被拒绝",
        3: "AVCaptureDevice 返回已授权",
    }
    return _report(
        "麦克风",
        mapping.get(raw, Status.UNKNOWN),
        detail_map.get(raw, f"未知状态码 {raw}"),
        _MIC_GUIDANCE,
    )


def _responsible_bundle_id() -> str | None:
    """沿父进程链找到终端宿主 App 的 Bundle ID；找不到返回 None。"""
    try:
        import psutil

        proc = psutil.Process()
        while proc.parent() is not None:
            proc = proc.parent()
            exe = proc.exe()
            if ".app/" not in exe:
                continue
            app_path = Path(exe.split(".app/")[0] + ".app")
            plist = app_path / "Contents" / "Info.plist"
            if plist.exists():
                result = subprocess.run(
                    ["defaults", "read", str(plist), "CFBundleIdentifier"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if result.returncode == 0:
                    return result.stdout.strip()
    except (OSError, ImportError):
        return None
    return None


def _automation() -> PermissionReport:
    if not _is_darwin():
        return _report("终端自动化", Status.UNSUPPORTED, "非 macOS 环境", _AUTO_GUIDANCE)
    bundle_id = _responsible_bundle_id()
    db_path = Path.home() / "Library" / "Application Support" / "com.apple.TCC" / "TCC.db"
    if not db_path.exists():
        return _report("终端自动化", Status.NOT_DETERMINED, "未找到用户 TCC 数据库", _AUTO_GUIDANCE)
    try:
        connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        if bundle_id:
            row = connection.execute(
                "SELECT auth_value FROM access WHERE service = ? AND client = ?",
                ("kTCCServiceAppleEvents", bundle_id),
            ).fetchone()
        else:
            row = None
        connection.close()
    except sqlite3.OperationalError as exc:
        return _report(
            "终端自动化",
            Status.UNKNOWN,
            f"TCC 数据库受系统保护不可读（{exc}）；首次发送 Apple Event 时系统弹窗确认",
            _AUTO_GUIDANCE,
        )
    if row is None:
        return _report(
            "终端自动化",
            Status.NOT_DETERMINED,
            f"未找到 {bundle_id or '当前宿主'} 的 Apple Events 条目",
            _AUTO_GUIDANCE,
        )
    auth_value = row[0]
    if auth_value == 2:
        return _report(
            "终端自动化",
            Status.AUTHORIZED,
            f"{bundle_id} 已允许发送 Apple Event",
            _AUTO_GUIDANCE,
        )
    if auth_value == 0:
        return _report(
            "终端自动化",
            Status.DENIED,
            f"{bundle_id} 被拒绝发送 Apple Event",
            _AUTO_GUIDANCE,
        )
    return _report("终端自动化", Status.UNKNOWN, f"auth_value={auth_value} 未识别", _AUTO_GUIDANCE)


def check_permissions() -> list[PermissionReport]:
    """返回三类权限的只读探测结果；顺序固定：屏幕录制、麦克风、终端自动化。"""
    return [_screen_capture(), _microphone(), _automation()]


def missing(reports: list[PermissionReport]) -> list[PermissionReport]:
    return [report for report in reports if not report.ok]
