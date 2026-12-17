"""Start HOSTLINK for laptop.

    hostlink-laptop.exe                 normal start (window)
    hostlink-laptop.exe --background    start minimised (used when starting with Windows)

For tests/automation: --data-dir DIR, --pair-server URL --pair-user U --pair-password P [--name N],
--trust USERNAME (same as ticking "Always allow" for that person).
"""
from __future__ import annotations

import argparse
import logging
import sys


def main() -> None:
    ap = argparse.ArgumentParser(prog="hostlink-laptop")
    ap.add_argument("--background", action="store_true")
    ap.add_argument("--updated", action="store_true", help=argparse.SUPPRESS)  # started by the updater
    ap.add_argument("--data-dir")
    ap.add_argument("--pair-server")
    ap.add_argument("--pair-user")
    ap.add_argument("--pair-password")
    ap.add_argument("--name")
    ap.add_argument("--trust", action="append", default=[])
    ap.add_argument("--self-test", metavar="FILE", help="check that every part loads, write the result to FILE, exit")
    a = ap.parse_args()
    if a.self_test:
        sys.exit(self_test(a.self_test))

    from . import system
    system.make_dpi_aware()
    d = system.data_dir(a.data_dir)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s",
                        handlers=[logging.FileHandler(d / "hostlink.log", encoding="utf-8")] +
                                 ([logging.StreamHandler()] if sys.stderr else []))
    store = system.Store(d)
    from . import updater
    updater.cleanup()
    if a.pair_server and not store.paired:
        from .agent import pair_with_login
        store.data.update(pair_with_login(a.pair_server, a.pair_user or "admin", a.pair_password or "",
                                          a.name or system.computer_name()))
        store.save()
    if a.trust:
        store.set("trusted", sorted(set(store.get("trusted", [])) | set(a.trust)))

    from .ui import App
    App(store, background=a.background, updated=a.updated).run()


def self_test(path: str) -> int:
    """Used by the release build: proves the packaged .exe has everything it needs."""
    lines, code = [], 0
    for name, check in (
        ("window", lambda: __import__("tkinter").Tcl().eval("info patchlevel")),
        ("screen", lambda: __import__("hostlink_desktop.screen", fromlist=["x"]).primary_monitor()),
        ("input", lambda: __import__("hostlink_desktop.control", fromlist=["x"]).Control().pointer()),
        ("webrtc", lambda: __import__("aiortc").RTCPeerConnection),
        ("video encoder", lambda: __import__("aiortc.codecs.vpx", fromlist=["x"]).Vp8Encoder()),
        ("network", lambda: (__import__("httpx"), __import__("websockets"))),
        ("battery", lambda: __import__("hostlink_desktop.system", fromlist=["x"]).battery()),
    ):
        try:
            lines.append(f"ok   {name}: {check()}")
        except Exception as e:  # report every failing part, not only the first
            lines.append(f"FAIL {name}: {e!r}")
            code = 1
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return code


if __name__ == "__main__":
    main()
