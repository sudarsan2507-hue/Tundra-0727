"""Test helper: finds the green ALLOW button on the (virtual) laptop screen and clicks it,
the way the laptop owner would. Prints where it clicked."""
import subprocess
import sys
import time

import mss
import numpy as np

end = time.time() + 20
while time.time() < end:
    with mss.mss() as s:
        img = np.array(s.grab(s.monitors[1]))[:, :, :3]  # BGR
    # ALLOW button colour #2e7d32 -> BGR (50, 125, 46)
    mask = (abs(img[:, :, 0].astype(int) - 50) < 8) & (abs(img[:, :, 1].astype(int) - 125) < 8) & (abs(img[:, :, 2].astype(int) - 46) < 8)
    ys, xs = np.nonzero(mask)
    if len(xs) > 500:
        x, y = int(xs.mean()), int(ys.mean())
        subprocess.run(["xdotool", "mousemove", str(x), str(y), "click", "1"], check=True)
        print(f"clicked ALLOW at {x},{y}")
        sys.exit(0)
    time.sleep(0.5)
print("ALLOW button not found")
sys.exit(1)
