"""In-app updates for the Windows .exe, like the phone app: CI publishes version.json next to
HOSTLINK-laptop.exe in the "latest-desktop" release. A newer build is downloaded, its SHA-256
checked, swapped in place of the running .exe (Windows allows renaming a running program),
and started; the old copy is deleted on the next start."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import httpx

from . import VERSION

VERSION_URL = "https://github.com/sudarsan2507-hue/Tundra-0727/releases/download/latest-desktop/version.json"


def build_number(version: str = VERSION) -> int:
    """"1.0.57" -> 57; development copies ("dev") are 0 and never update themselves."""
    try:
        return int(version.rsplit(".", 1)[1])
    except (IndexError, ValueError):
        return 0


def can_update() -> bool:
    return bool(getattr(sys, "frozen", False)) and sys.platform == "win32" and build_number() > 0


def check(url: str = VERSION_URL, current: int | None = None) -> dict | None:
    """The newer release's info, or None (up to date, or the check failed)."""
    try:
        r = httpx.get(url, timeout=20, follow_redirects=True, headers={"Cache-Control": "no-cache"})
        r.raise_for_status()
        j = r.json()
        return j if int(j["build"]) > (build_number() if current is None else current) else None
    except Exception:
        return None


def download(info: dict, target: Path, progress=lambda pct: None) -> Path:
    """Downloads to target and verifies the SHA-256; a bad download is deleted, never run."""
    h = hashlib.sha256()
    with httpx.stream("GET", info["url"], timeout=60, follow_redirects=True) as r:
        r.raise_for_status()
        total, done, last = int(r.headers.get("content-length") or 0), 0, -1
        with open(target, "wb") as f:
            for chunk in r.iter_bytes(256 * 1024):
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                pct = done * 100 // total if total else -1
                if pct != last:
                    last = pct
                    progress(pct)
    if h.hexdigest().lower() != str(info["sha256"]).lower():
        target.unlink(missing_ok=True)
        raise ValueError("the downloaded update is damaged (checksum mismatch)")
    return target


def swap(new: Path, exe: Path) -> Path:
    """Puts new in place of exe (exe may be running). Returns where the old copy went."""
    old = exe.with_name(exe.stem + ".old" + exe.suffix)
    old.unlink(missing_ok=True)
    os.replace(exe, old)
    try:
        os.replace(new, exe)
    except Exception:
        os.replace(old, exe)  # put the working copy back
        raise
    return old


def install_and_restart(new: Path) -> None:
    exe = Path(sys.executable)
    swap(new, exe)
    subprocess.Popen([str(exe), "--updated"], close_fds=True, creationflags=0x00000008)  # DETACHED_PROCESS


def cleanup() -> None:
    """Deletes the previous version left behind by an update."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        for p in (exe.with_name(exe.stem + ".old" + exe.suffix), exe.with_name(exe.stem + ".new" + exe.suffix)):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass  # still locked for a moment after the restart; next start removes it
