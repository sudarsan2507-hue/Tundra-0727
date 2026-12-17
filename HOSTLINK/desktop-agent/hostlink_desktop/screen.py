"""Screen capture as a WebRTC video track (aiortc), with the mouse pointer drawn in."""
from __future__ import annotations

import asyncio
import fractions
import time
from concurrent.futures import ThreadPoolExecutor

import mss
import numpy as np
from aiortc import VideoStreamTrack
from av import VideoFrame

VIDEO_CLOCK = 90000


def primary_monitor() -> dict:
    with mss.mss() as s:
        return dict(s.monitors[1] if len(s.monitors) > 1 else s.monitors[0])


def fit(w: int, h: int, max_w: int) -> tuple[int, int]:
    """Scale (w, h) so the longer side is at most max_w*16/9-ish: the width limit applies to the
    shorter side, like on the phone (max_width 1080 -> 1920x1080 for a landscape screen)."""
    short = min(w, h)
    scale = min(1.0, max_w / short) if short else 1.0
    return max(2, int(w * scale) // 2 * 2), max(2, int(h * scale) // 2 * 2)


def _draw_pointer(img: np.ndarray, x: int, y: int) -> None:
    """A small white arrow with a black outline at (x, y), so the viewer can see the mouse."""
    h, w = img.shape[:2]
    for i in range(16):  # rows of the arrow: width grows with i
        yy = y + i
        if not 0 <= yy < h:
            continue
        x0, x1 = x, x + i // 2 + 1
        a, b = max(0, x0), min(w, x1 + 1)
        if a < b:
            img[yy, a:b, :3] = 255
            if 0 <= x0 < w:
                img[yy, x0, :3] = 0
            if 0 <= x1 < w:
                img[yy, x1, :3] = 0


class ScreenTrack(VideoStreamTrack):
    def __init__(self, max_width: int, max_fps: int, pointer):
        super().__init__()
        self.max_width, self.fps = max_width, max(1, min(30, max_fps))
        self.pointer = pointer  # () -> (x, y) in screen pixels, or None
        # mss on Windows keeps GDI handles that only work in the thread that made them, so one
        # thread of our own makes the mss object and does every grab (a shared pool gave black/no video)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="capture")
        self.sct = None
        self.mon = primary_monitor()
        self.size = fit(self.mon["width"], self.mon["height"], max_width)
        self._start: float | None = None
        self._n = 0

    async def recv(self) -> VideoFrame:
        if self._start is None:
            self._start = time.monotonic()
        self._n += 1
        wait = self._start + self._n / self.fps - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        img = await asyncio.get_running_loop().run_in_executor(self.pool, self._grab)
        frame = VideoFrame.from_ndarray(img, format="bgra").reformat(width=self.size[0], height=self.size[1], format="yuv420p")
        frame.pts = int((time.monotonic() - self._start) * VIDEO_CLOCK)
        frame.time_base = fractions.Fraction(1, VIDEO_CLOCK)
        return frame

    def _grab(self) -> np.ndarray:
        # the monitor list is re-read now and then so a resolution change or rotation is followed
        if self._n % (self.fps * 3) == 0:
            self.mon = primary_monitor()
            self.size = fit(self.mon["width"], self.mon["height"], self.max_width)
        if self.sct is None:
            self.sct = mss.mss()
        img = np.array(self.sct.grab(self.mon))  # BGRA, physical pixels
        p = self.pointer()
        if p is not None:
            _draw_pointer(img, int(p[0] - self.mon["left"]), int(p[1] - self.mon["top"]))
        return img

    def stop(self) -> None:
        super().stop()
        try:  # stop() can be called twice (by us and when the connection closes)
            self.pool.submit(self._close)
            self.pool.shutdown(wait=False)
        except RuntimeError:
            pass

    def _close(self) -> None:
        try:
            if self.sct is not None:
                self.sct.close()
        except Exception:
            pass
        self.sct = None
