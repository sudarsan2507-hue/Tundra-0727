// Drives the real dashboard in headless Chromium against a live backend and the WebRTC simulator.
// Run via ./run-browser-e2e.sh (which starts everything).
import { createRequire } from "node:module";
const require = createRequire(import.meta.url); // honours NODE_PATH (global playwright install)
const { chromium, devices } = require("playwright");
const MOBILE = !!process.env.MOBILE; // run as a phone browser (touch, small screen)
import fs from "node:fs";

const BASE = process.env.DASH_URL ?? "http://127.0.0.1:5173";
const INPUT_LOG = process.env.INPUT_LOG;
const OUT = process.env.OUT_DIR ?? ".";
const step = (s) => console.log(`[e2e] ${s}`);

const browser = await chromium.launch({ args: ["--disable-features=WebRtcHideLocalIpsWithMdns"] });
const page = MOBILE ? await (await browser.newContext({ ...devices["Pixel 7"] })).newPage()
  : await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 2 });
page.on("websocket", (ws) => { ws.on("framesent", (f) => { if (String(f.payload).includes('"input"')) console.log("[ws>]", f.payload); }); ws.on("framereceived", (f) => { if (String(f.payload).includes('"error"')) console.log("[ws<]", f.payload); }); });
page.on("console", (m) => { if (m.type() === "error") console.log("[browser]", m.text()); });
try {
  await page.goto(BASE);
  await page.fill("input[autocomplete=username]", "admin");
  await page.fill("input[type=password]", "admin-password-123");
  await page.click("button:has-text('Sign in')");
  await page.waitForSelector("text=Registered devices");
  step("logged in, dashboard shows tiles");
  await page.screenshot({ path: `${OUT}/01-dashboard.png` });

  await page.click(".nav >> text=Devices");
  await page.waitForSelector("text=WebRTC Sim");
  await page.waitForSelector("td >> text=online");
  step("device list shows simulator online");
  await page.screenshot({ path: `${OUT}/02-devices.png` });
  await page.click("a:has-text('Simulator')");
  await page.click("button:has-text('Start remote session')");
  await page.waitForURL(/\/sessions\//);
  await page.waitForSelector(".badge:has-text('active')");
  step("session active (device accepted)");

  if (process.env.FORCE_TURN) { await page.click(".settings summary"); await page.check("text=Force TURN relay"); await page.click(".settings summary"); }
  await page.click("button:has-text('Start screen view')");
  await page.waitForFunction(() => { const v = document.querySelector("video"); return v && v.videoWidth > 0 && v.currentTime > 0.5; }, null, { timeout: 30000 });
  const dims = await page.evaluate(() => { const v = document.querySelector("video"); return `${v.videoWidth}x${v.videoHeight}`; });
  step(`WebRTC video playing: ${dims}`);
  await page.waitForSelector(".qdot");
  await page.waitForTimeout(2500);
  const stats = await page.getAttribute(".qdot", "title");
  step(`stats: ${stats}`);
  if (process.env.FORCE_TURN && !stats.includes("(TURN)")) throw new Error("expected a TURN relay route");
  await page.screenshot({ path: `${OUT}/03-remote-session.png` });

  const box = await page.locator("video").boundingBox();
  if (MOBILE) {
    await page.touchscreen.tap(box.x + box.width / 2, box.y + box.height / 2);
    await page.waitForTimeout(300);
  } else {
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height * 0.8);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height * 0.3, { steps: 8 });
  await page.mouse.up();
  // mouse wheel over the phone must scroll the phone, not the web page
  const before = await page.evaluate(() => [window.scrollY, document.querySelector(".session-right")?.scrollTop ?? 0]);
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.wheel(0, 400);
  await page.waitForTimeout(300);
  const after = await page.evaluate(() => [window.scrollY, document.querySelector(".session-right")?.scrollTop ?? 0]);
  if (before.join() !== after.join()) throw new Error(`page scrolled under the phone: ${before} -> ${after}`);
  const pageFits = await page.evaluate(() => document.documentElement.scrollHeight <= window.innerHeight + 1);
  if (!pageFits) throw new Error("session page does not fit the window");
  step("wheel over phone did not scroll the page; session page fits the window");
  }
  await page.fill("input[placeholder^='Type into']", "hello hostlink");
  await page.click("button:text-is('Send')");
  await page.click("button[title='Back']");
  await page.click("button:has-text('Device info')");
  await page.click("button:has-text('Refresh device info')");
  await page.waitForSelector("pre.json >> text=WebRTC Sim");
  step("device.info command round-trip shown in panel");
  await page.waitForTimeout(1000);

  const inputs = fs.readFileSync(INPUT_LOG, "utf8").trim().split("\n").map((l) => JSON.parse(l));
  const kinds = inputs.map((i) => i.action);
  step(`device received inputs: ${JSON.stringify(inputs.map(({ ts, ...r }) => r))}`);
  for (const k of MOBILE ? ["tap", "text", "key"] : ["tap", "swipe", "text", "key", "scroll"]) if (!kinds.includes(k)) throw new Error(`missing ${k} input`);
  const tap = inputs.find((i) => i.action === "tap");
  if (Math.abs(tap.x - 0.5) > 0.02 || Math.abs(tap.y - 0.5) > 0.02) throw new Error(`tap mapped wrongly: ${tap.x},${tap.y}`);

  await page.click("button:has-text('Disconnect')");
  await page.waitForSelector("text=Session ended by host");
  step("disconnect ended the session");
  await page.screenshot({ path: `${OUT}/04-ended.png` });
  console.log("[e2e] PASS");
} catch (e) {
  await page.screenshot({ path: `${OUT}/failure.png` }).catch(() => {});
  console.error("[e2e] FAIL", e);
  process.exitCode = 1;
} finally {
  await browser.close();
}
