import { describe, expect, it } from "vitest";
import { classify, toVideoCoords, wheelToScroll } from "./gestures";

describe("gestures", () => {
  it("maps coordinates with letterboxing", () => {
    // 1000x1000 box, 500x1000 portrait video -> 500px wide image centred at x=250..750
    const r = { left: 0, top: 0, width: 1000, height: 1000 };
    expect(toVideoCoords(500, 500, r, 500, 1000)).toEqual({ x: 0.5, y: 0.5 });
    expect(toVideoCoords(250, 0, r, 500, 1000)).toEqual({ x: 0, y: 0 });
    expect(toVideoCoords(100, 500, r, 500, 1000)).toBeNull();
  });
  it("classifies tap / long press / swipe", () => {
    expect(classify({ x: 0.5, y: 0.5, t: 0 }, { x: 0.505, y: 0.5, t: 100 }).action).toBe("tap");
    expect(classify({ x: 0.5, y: 0.5, t: 0 }, { x: 0.5, y: 0.5, t: 800 }).action).toBe("long_press");
    const s = classify({ x: 0.5, y: 0.8, t: 0 }, { x: 0.5, y: 0.2, t: 300 });
    expect(s).toEqual({ action: "swipe", x: 0.5, y: 0.8, x2: 0.5, y2: 0.2, duration_ms: 300 });
  });
  it("maps wheel to scroll", () => {
    expect(wheelToScroll(0, 120, { x: 0.5, y: 0.5 })).toMatchObject({ action: "scroll", direction: "down" });
    expect(wheelToScroll(-50, 3, { x: 0.5, y: 0.5 })).toMatchObject({ direction: "left" });
  });
});
