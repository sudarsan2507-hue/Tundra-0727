// Drives the dashboard against the real HOSTLINK laptop program on a virtual screen.
import { createRequire } from "node:module";
import { execSync } from "node:child_process";
import fs from "node:fs";
const require = createRequire(import.meta.url);
const { chromium, devices } = require("playwright");

const BASE = process.env.DASH_URL, OUT = process.env.OUT_DIR ?? ".", TARGET = process.env.TARGET;
const MOBILE = !!process.env.MOBILE;
const step = (s) => console.log(`[e2e] ${s}`);
const target = () => fs.readFileSync(TARGET, "utf8").split("\n");
const pointer = () => execSync("xdotool getmouselocation").toString(); // x:640 y:360 screen:0 window:...
const waitFor = async (fn, what, ms = 10000) => { const end = Date.now() + ms; while (Date.now() < end) { if (fn()) return; await new Promise((r) => setTimeout(r, 200)); } throw new Error(`timed out: ${what}`); };

const browser = await chromium.launch({ args: ["--disable-features=WebRtcHideLocalIpsWithMdns"] });
const page = MOBILE ? await (await browser.newContext({ ...devices[process.env.LAND ? "Pixel 7 landscape" : "Pixel 7"] })).newPage()
  : await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 });
page.on("console", (m) => { if (m.type() === "error") console.log("[browser]", m.text()); });
try {
  await page.goto(BASE);
  await page.fill("input[autocomplete=username]", "admin");
  await page.fill("input[type=password]", "admin-password-123");
  await page.click("button:has-text('Sign in')");
  await page.click(".nav >> text=Devices");
  await page.waitForSelector("td >> text=Linux");
  step("laptop listed and online");
  await page.click("a:has-text('Test Laptop')");
  await page.click("button:has-text('Start remote session')");
  await page.waitForURL(/\/sessions\//);
  if (process.env.ASK) {
    // the owner sees the question on the laptop and presses ALLOW
    step(execSync(process.env.ALLOW_CMD).toString().trim());
    await page.waitForSelector(".badge:has-text('active')", { timeout: 15000 });
    step("session active (owner pressed ALLOW on the laptop)");
  } else {
    await page.waitForSelector(".badge:has-text('active')", { timeout: 15000 });
    step("session active (owner had chosen 'always allow')");
  }
  await page.click("button:has-text('Start screen view')");
  await page.waitForFunction(() => { const v = document.querySelector("video"); return v && v.videoWidth > 0 && v.currentTime > 0.5; }, null, { timeout: 40000 });
  const dims = await page.evaluate(() => `${document.querySelector("video").videoWidth}x${document.querySelector("video").videoHeight}`);
  step(`laptop screen playing: ${dims}`);
  if (!dims.startsWith("1280x720")) throw new Error("expected the full 1280x720 screen");
  await page.waitForSelector("button[title^='Switch window']");
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/desktop-session.png` });

  if (MOBILE) {
    // a laptop on a phone opens straight in the full view
    await page.waitForSelector(".stage.focus", { timeout: 5000 });
    const vb = await page.locator(".screen").boundingBox();
    step(`full view on: laptop picture ${Math.round(vb.width)}x${Math.round(vb.height)} of ${page.viewportSize().width}x${page.viewportSize().height} screen`);
    await page.screenshot({ path: `${OUT}/desktop-focus.png` });
    const scale = () => page.evaluate(() => Number(/scale\(([\d.]+)\)/.exec(document.querySelector("video").style.transform)?.[1] ?? 1));
    await page.click("button[title^='Zoom in']");
    if (Math.abs((await scale()) - 1.5) > 0.01) throw new Error("zoom button did not zoom");
    await page.click("button[title='Back to normal size']");
    // two-finger pinch (real touch events) zooms in and sends nothing to the laptop
    const before = target()[1];
    const cdp = await page.context().newCDPSession(page);
    const c = { x: vb.x + vb.width / 2, y: vb.y + vb.height / 2 };
    const tp = (d) => [{ x: c.x - d, y: c.y, id: 1 }, { x: c.x + d, y: c.y, id: 2 }];
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: tp(20) });
    for (let d = 30; d <= 90; d += 10) await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: tp(d) });
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await page.waitForTimeout(500);
    const z = await scale();
    if (z < 2) throw new Error(`pinch did not zoom (scale ${z})`);
    if (target()[1] !== before) throw new Error("pinch was sent to the laptop as a click");
    step(`pinch zoom works (x${z.toFixed(1)}) and is not sent as a click`);
    await page.screenshot({ path: `${OUT}/desktop-zoomed.png` });
    await page.click("button[title='Back to normal size']");
  }
  const box = await page.locator("video").boundingBox();
  const at = (fx, fy) => [box.x + box.width * fx, box.y + box.height * fy];
  // click the text box in the middle of the laptop screen
  if (MOBILE) await page.touchscreen.tap(...at(0.5, 0.5)); else await page.mouse.click(...at(0.5, 0.5));
  await waitFor(() => /x:6[34]\d y:3[56]\d/.test(pointer()) && target()[1].includes("L"), "click at the centre of the laptop screen");
  step(`click arrived: pointer ${pointer().split(" screen")[0]}`);
  if (MOBILE) { await page.click("button[title='Leave full view']"); step("left the full view"); }
  await page.fill("input[placeholder^='Type on the laptop']", "hello laptop");
  await page.click("button:text-is('Send')");
  await waitFor(() => target()[0] === "hello laptop", "typed text in the laptop app");
  step("typing arrived in the laptop app");
  await page.click(".pc-keys summary");
  await page.click(".pc-keys-pop button:text-is('Select all')");
  await page.click(".pc-keys summary");
  await waitFor(() => target()[1].includes("A"), "Ctrl+A arrived as a key combination");
  await page.click("button[title='Esc']");
  step("key combination (Ctrl+A) and Esc worked");
  // Ctrl stays held for clicks until tapped off (pick several tabs)
  await page.click("button[title^='Hold Ctrl']");
  Object.assign(box, await page.locator("video").boundingBox()); // the layout changed after leaving the full view
  if (MOBILE) await page.touchscreen.tap(...at(0.5, 0.5)); else await page.mouse.click(...at(0.5, 0.5));
  await waitFor(() => target()[1].includes("C"), "ctrl + click");
  await page.click("button[title^='Hold Ctrl']");
  step("Ctrl + click arrived (several tabs can be picked)");
  if (!MOBILE) {
    await page.mouse.click(...at(0.5, 0.5), { button: "right" });
    await waitFor(() => target()[1].includes("R"), "right click");
    step("right click arrived");
  }
  if (process.env.ASK) {
    // the laptop owner presses Stop on the red bar
    step(execSync(process.env.STOP_CMD).toString().trim());
    await page.waitForSelector("text=ended by the laptop owner", { timeout: 10000 });
    step("owner's Stop ended the session on the website too");
  } else {
    await page.click("button:has-text('Disconnect')");
    await page.waitForSelector("text=Session ended by host");
    step("disconnect ended the session");
  }
  console.log("[e2e] PASS");
} catch (e) {
  await page.screenshot({ path: `${OUT}/desktop-failure.png` }).catch(() => {});
  console.error("[e2e] FAIL", e);
  process.exitCode = 1;
} finally {
  await browser.close();
}
