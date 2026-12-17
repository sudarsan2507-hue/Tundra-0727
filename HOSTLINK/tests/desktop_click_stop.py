"""Test helper: clicks "Stop" on the red "... is controlling this laptop" bar (top of the screen)."""
import subprocess
import sys

import mss
import numpy as np

with mss.mss() as s:
    img = np.array(s.grab(s.monitors[1]))[:60, :, :3]  # the bar sits at the top
# bar colour #c62828 -> BGR (40, 40, 198)
mask = (abs(img[:, :, 0].astype(int) - 40) < 10) & (abs(img[:, :, 1].astype(int) - 40) < 10) & (abs(img[:, :, 2].astype(int) - 198) < 10)
ys, xs = np.nonzero(mask)
if len(xs) < 200:
    print("red bar not found"); sys.exit(1)
x, y = int(xs.max()) - 25, int(ys.mean())  # Stop is the white button at the bar's right end
subprocess.run(["xdotool", "mousemove", str(x), str(y), "click", "1"], check=True)
print(f"clicked Stop on the red bar at {x},{y}")
