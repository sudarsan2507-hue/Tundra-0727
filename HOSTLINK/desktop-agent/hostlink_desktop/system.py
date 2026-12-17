"""Operating-system pieces: where settings live, protecting the device secret, staying awake,
the laptop lid, starting with Windows, and basic computer info. Windows first; macOS and
Linux get what is easy and safe (the rest does nothing there)."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import platform
import re
import socket
import subprocess
import sys
from pathlib import Path

WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"
APP = "HOSTLINK"


def os_label() -> str:
    """Short OS name for the device list (max 32 characters)."""
    if WIN:
        build = sys.getwindowsversion().build
        return f"Windows {'11' if build >= 22000 else platform.release()}"[:32]
    if MAC:
        return f"macOS {platform.mac_ver()[0]}"[:32]
    return f"Linux {platform.release()}"[:32]


def computer_name() -> str:
    return (os.environ.get("COMPUTERNAME") or socket.gethostname() or "Laptop")[:128]


def make_dpi_aware() -> None:
    """Screen capture and mouse positions both in real pixels (Windows display scaling)."""
    if WIN:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


# ------------------------------------------------------------------ settings + secret

def data_dir(override: str | None = None) -> Path:
    if override:
        d = Path(override)
    elif WIN:
        d = Path(os.environ.get("APPDATA", Path.home())) / APP
    elif MAC:
        d = Path.home() / "Library" / "Application Support" / APP
    else:
        d = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "hostlink"
    d.mkdir(parents=True, exist_ok=True)
    return d


if WIN:
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _dpapi(data: bytes, protect: bool) -> bytes:
        buf = ctypes.create_string_buffer(data, len(data))
        src, out = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
        fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
        if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):  # 0x1 = no UI
            raise OSError("Windows could not protect the HOSTLINK key")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(out.pbData)


def protect(secret: bytes) -> str:
    """On Windows the device secret is locked to this Windows user (DPAPI)."""
    if WIN:
        return "dpapi:" + base64.b64encode(_dpapi(secret, True)).decode()
    return "plain:" + base64.b64encode(secret).decode()


def unprotect(text: str) -> bytes:
    kind, _, b = text.partition(":")
    raw = base64.b64decode(b)
    return _dpapi(raw, False) if kind == "dpapi" else raw


class Store:
    """settings.json: pairing (secret protected), options, people always allowed."""

    # Background options are off until the owner ticks them.
    DEFAULTS = {"autostart": False, "stay_awake": False, "lid_keep_running": False, "trusted": [], "server": ""}

    def __init__(self, directory: Path):
        self.path = directory / "settings.json"
        try:
            self.data = {**self.DEFAULTS, **json.loads(self.path.read_text())}
        except Exception:
            self.data = dict(self.DEFAULTS)
        if not self.data.get("bg_off_v2"):  # older versions had them on by default: turn them off once
            self.data.update(autostart=False, stay_awake=False, lid_keep_running=False, bg_off_v2=True)
            try:
                self.save()
            except OSError:
                pass

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1))
        if not WIN:
            os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def get(self, k, default=None):
        return self.data.get(k, default)

    def set(self, k, v) -> None:
        self.data[k] = v
        self.save()

    @property
    def paired(self) -> bool:
        return bool(self.data.get("device_id") and self.data.get("ws_url") and self.data.get("secret"))

    def secret(self) -> bytes:
        return unprotect(self.data["secret"])

    def unpair(self) -> None:
        for k in ("device_id", "ws_url", "secret"):
            self.data.pop(k, None)
        self.save()


# ------------------------------------------------------------------ stay awake

_ES_CONTINUOUS, _ES_SYSTEM, _ES_DISPLAY = 0x80000000, 0x00000001, 0x00000002
_caffeinate: subprocess.Popen | None = None


def hide_from_capture(win) -> None:
    """Windows 10 (2004+) / 11: keep a window (the red bar) out of the screen picture, so it never
    covers what the controller sees. The owner still sees it. Ignored elsewhere."""
    if not WIN:
        return
    try:
        hwnd = int(win.wm_frame(), 16)
        ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, 0x11)  # WDA_EXCLUDEFROMCAPTURE
    except Exception:
        pass


def keep_awake(system: bool, display: bool = False) -> None:
    """system: the computer never sleeps on its own while HOSTLINK runs (until the battery is empty).
    display: the screen stays on too (used during a session so the picture never goes dark).
    Must be called from the same long-lived thread each time (Windows keeps it per thread)."""
    global _caffeinate
    if WIN:
        flags = _ES_CONTINUOUS | (_ES_SYSTEM if system or display else 0) | (_ES_DISPLAY if display else 0)
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    elif MAC:
        if _caffeinate:
            _caffeinate.terminate()
            _caffeinate = None
        if system or display:
            _caffeinate = subprocess.Popen(["caffeinate", "-i"] + (["-d"] if display else []) + ["-w", str(os.getpid())])


# ------------------------------------------------------------------ laptop lid (Windows)

_LID = ["SCHEME_CURRENT", "SUB_BUTTONS", "LIDACTION"]
_NO_WINDOW = 0x08000000


def _powercfg(*args: str) -> str:
    return subprocess.run(["powercfg", *args], capture_output=True, text=True, creationflags=_NO_WINDOW, timeout=15).stdout


def lid_actions() -> tuple[int, int] | None:
    """Current (plugged-in, on-battery) lid action: 0 nothing, 1 sleep, 2 hibernate, 3 shut down."""
    if not WIN:
        return None
    vals = re.findall(r"0x([0-9a-fA-F]{8})", _powercfg("/query", *_LID).split("LIDACTION")[-1])
    return (int(vals[-2], 16), int(vals[-1], 16)) if len(vals) >= 2 else None


def set_lid_actions(ac: int, dc: int) -> bool:
    if not WIN:
        return False
    _powercfg("/setacvalueindex", *_LID, str(ac))
    _powercfg("/setdcvalueindex", *_LID, str(dc))
    _powercfg("/setactive", "SCHEME_CURRENT")
    return lid_actions() == (ac, dc)


def apply_lid_option(store: Store) -> str:
    """Closing the lid does nothing (keeps running) while the option is on; the previous
    setting is saved and put back when it is turned off."""
    if not WIN:
        return "lid option is Windows only"
    now = lid_actions()
    if now is None:
        return "could not read the lid setting"
    if store.get("lid_keep_running"):
        if now != (0, 0):
            store.set("lid_saved", list(now))
            if not set_lid_actions(0, 0):
                return "Windows did not allow changing the lid setting"
        return "closing the lid keeps the laptop running"
    saved = store.get("lid_saved")
    if saved and now == (0, 0):
        set_lid_actions(*saved)
    return "closing the lid uses your normal Windows setting"


# ------------------------------------------------------------------ start with Windows

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def set_autostart(on: bool) -> None:
    if not WIN or not getattr(sys, "frozen", False):  # only the installed .exe registers itself
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP, 0, winreg.REG_SZ, f'"{sys.executable}" --background')
        else:
            try:
                winreg.DeleteValue(k, APP)
            except FileNotFoundError:
                pass


# ------------------------------------------------------------------ info for the dashboard

def battery() -> tuple[int | None, bool | None]:
    try:
        import psutil
        b = psutil.sensors_battery()
        return (int(b.percent), bool(b.power_plugged)) if b else (None, None)
    except Exception:
        return None, None


def info() -> dict:
    pct, plugged = battery()
    d: dict = {"device": {"name": computer_name(), "os": os_label(), "machine": platform.machine(),
                          "processor": platform.processor()[:80]},
               "battery": {"percent": pct, "charging": plugged}}
    try:
        import psutil
        vm, du = psutil.virtual_memory(), psutil.disk_usage(str(Path.home().anchor or "/"))
        d["memory"] = {"total_bytes": vm.total, "available_bytes": vm.available}
        d["storage"] = {"total_bytes": du.total, "free_bytes": du.free}
        d["uptime_s"] = int(__import__("time").time() - psutil.boot_time())
    except Exception:
        pass
    return d
