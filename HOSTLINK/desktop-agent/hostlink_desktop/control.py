"""Turns HOSTLINK remote input (taps, swipes, keys, text from a phone or browser) into real
mouse and keyboard actions on this computer."""
from __future__ import annotations

import sys
import threading
import time

from pynput.keyboard import Controller as Keyboard, Key
from pynput.mouse import Button, Controller as Mouse

from .screen import primary_monitor

MAC = sys.platform == "darwin"
CTRL = Key.cmd if MAC else Key.ctrl

MODS = {"ctrl": CTRL, "shift": Key.shift}  # held during a click ("mods")

# key name (sent by the dashboard) -> keys pressed together
KEYS: dict[str, list] = {
    "back": [Key.cmd, "["] if MAC else [Key.alt, Key.left],
    "home": [Key.f11] if MAC else [Key.cmd, "d"],                 # show desktop
    "show_desktop": [Key.f11] if MAC else [Key.cmd, "d"],
    "recents": [Key.ctrl, Key.up] if MAC else [Key.cmd, Key.tab],  # task view / Mission Control
    "task_view": [Key.ctrl, Key.up] if MAC else [Key.cmd, Key.tab],
    "notifications": [Key.cmd, "n"],
    "quick_settings": [Key.cmd, "a"],
    "enter": [Key.enter], "backspace": [Key.backspace], "escape": [Key.esc], "tab": [Key.tab],
    "space": [Key.space], "delete": [Key.delete], "win": [Key.cmd],
    "copy": [CTRL, "c"], "paste": [CTRL, "v"], "cut": [CTRL, "x"], "select_all": [CTRL, "a"],
    "undo": [CTRL, "z"], "redo": [CTRL, Key.shift, "z"] if MAC else [CTRL, "y"],
    "arrow_up": [Key.up], "arrow_down": [Key.down], "arrow_left": [Key.left], "arrow_right": [Key.right],
    "page_up": [Key.page_up], "page_down": [Key.page_down],
    "close_window": [Key.cmd, "w"] if MAC else [Key.alt, Key.f4],
    "task_manager": [Key.cmd, Key.alt, Key.esc] if MAC else [Key.ctrl, Key.shift, Key.esc],
}


class Control:
    def __init__(self):
        self.mouse = Mouse()
        self.kb = Keyboard()
        self._switch_timer: threading.Timer | None = None
        self._switch_key = Key.cmd if MAC else Key.alt

    def pointer(self):
        try:
            return self.mouse.position
        except Exception:
            return None

    def _xy(self, x: float, y: float) -> tuple[int, int]:
        m = primary_monitor()
        return (int(m["left"] + min(max(x, 0.0), 1.0) * (m["width"] - 1)),
                int(m["top"] + min(max(y, 0.0), 1.0) * (m["height"] - 1)))

    def apply(self, p: dict) -> str | None:
        """Runs one input. Returns an error message for the operator, or None."""
        a = p.get("action")
        mods = [MODS[m] for m in (p.get("mods") or []) if m in MODS]
        if mods and a in ("tap", "long_press", "swipe"):
            for m in mods:  # ctrl / shift held during the click: pick several tabs, files or lines
                self.kb.press(m)
            try:
                return self.apply({k: v for k, v in p.items() if k != "mods"})
            finally:
                for m in reversed(mods):
                    self.kb.release(m)
        if a in ("tap", "long_press"):
            self.mouse.position = self._xy(p["x"], p["y"])
            time.sleep(0.02)
            self.mouse.click(Button.right if a == "long_press" else Button.left)  # long press = right click
        elif a == "swipe":
            x1, y1 = self._xy(p["x"], p["y"])
            x2, y2 = self._xy(p["x2"], p["y2"])
            if p.get("drag"):
                self._drag(x1, y1, x2, y2, int(p.get("duration_ms") or 300))
            else:  # a finger swipe scrolls, like on a phone: content follows the finger
                self.mouse.position = (x1, y1)
                m = primary_monitor()
                steps_y = round((y2 - y1) / max(1, m["height"]) * 20)
                steps_x = round((x2 - x1) / max(1, m["width"]) * 20)
                if steps_y or steps_x:
                    self.mouse.scroll(-steps_x, steps_y)
        elif a == "scroll":
            self.mouse.position = self._xy(p["x"], p["y"])
            d = p.get("direction")
            self.mouse.scroll({"left": -3, "right": 3}.get(d, 0), {"up": 3, "down": -3}.get(d, 0))
        elif a == "text":
            self.kb.type(p.get("text", ""))
        elif a == "key":
            k = p.get("key", "")
            if k == "alt_tab":
                self._alt_tab()
            elif k in KEYS:
                self._combo(KEYS[k])
            else:
                return f"key '{k}' is not available on this computer"
        else:
            return f"'{a}' is not supported on this computer"
        return None

    def _combo(self, keys: list) -> None:
        for k in keys:
            self.kb.press(k)
        for k in reversed(keys):
            self.kb.release(k)

    def _drag(self, x1: int, y1: int, x2: int, y2: int, ms: int) -> None:
        self.mouse.position = (x1, y1)
        self.mouse.press(Button.left)
        steps = max(5, min(40, ms // 15))
        for i in range(1, steps + 1):
            self.mouse.position = (x1 + (x2 - x1) * i // steps, y1 + (y2 - y1) * i // steps)
            time.sleep(ms / 1000 / steps)
        self.mouse.release(Button.left)

    def _alt_tab(self) -> None:
        """Alt+Tab that can be pressed again within 1.2 s to go further back, like holding Alt."""
        if self._switch_timer is None:
            self.kb.press(self._switch_key)
        else:
            self._switch_timer.cancel()
        self.kb.press(Key.tab)
        self.kb.release(Key.tab)
        self._switch_timer = threading.Timer(1.2, self._release_switch)
        self._switch_timer.start()

    def _release_switch(self) -> None:
        self._switch_timer = None
        self.kb.release(self._switch_key)
