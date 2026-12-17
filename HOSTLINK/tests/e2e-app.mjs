// The dashboard as the HOSTLINK phone app shows it (HostLinkApp bridge present): device cards,
// one tap Connect, picture and full view start by themselves, a tap reaches the laptop.
import { createRequire } from "node:module";
import { execSync } from "node:child_process";
import fs from "node:fs";
const require = createRequire(import.meta.url);
const { chromium, devices } = require("playwright");

const BASE = process.env.DASH_URL, OUT = process.env.OUT_DIR ?? ".", TARGET = process.env.TARGET;
const step = (s) => console.log(`[e2e] ${s}`);
const target = () => fs.readFileSync(TARGET, "utf8").split("\n");
const waitFor = async (fn, what, ms = 10000) => { const end = Date.now() + ms; while (Date.now() < end) { if (fn()) return; await new Promise((r) => setTimeout(r, 200)); } throw new Error(`timed out: ${what}`); };

const browser = await chromium.launch({ args: ["--disable-features=WebRtcHideLocalIpsWithMdns"] });
const ctx = await browser.newContext({ ...devices["Pixel 7"] });
await ctx.addInitScript(() => {
  window.bridgeCalls = [];
  window.HostLinkApp = { setLandscape: (on) => window.bridgeCalls.push(`land:${on}`), setImmersive: (on) => window.bridgeCalls.push(`imm:${on}`) };
});
const page = await ctx.newPage();
page.on("console", (m) => { if (m.type() === "error") console.log("[browser]", m.text()); });
try {
  await page.goto(BASE);
  await page.fill("input[autocomplete=username]", "admin");
  await page.fill("input[type=password]", "admin-password-123");
  await page.click("button:has-text('Sign in')");
  await page.waitForSelector(".dev-card:has-text('Test Laptop')");
  if (await page.locator(".nav").count()) throw new Error("side menu shown inside the app");
  step("app home: laptop card, no side menu");
  await page.screenshot({ path: `${OUT}/app-home.png` });
  await page.click(".dev-card:has-text('Test Laptop') button:has-text('Connect')");
  await page.waitForURL(/\/sessions\//);
  await page.waitForFunction(() => { const v = document.querySelector("video"); return v && v.videoWidth > 0 && v.currentTime > 0.5; }, null, { timeout: 40000 });
  step("one tap Connect: picture started by itself");
  await page.waitForSelector(".stage.focus", { timeout: 5000 });
  const calls = await page.evaluate(() => window.bridgeCalls.join(","));
  if (!calls.includes("land:true")) throw new Error(`phone not turned sideways: ${calls}`);
  step("full view on, phone turned sideways");
  await page.screenshot({ path: `${OUT}/app-session.png` });
  const box = await page.locator("video").boundingBox();
  const before = target()[1];
  await page.touchscreen.tap(box.x + box.width / 2, box.y + box.height / 2);
  await waitFor(() => target()[1].length > before.length, "tap reached the laptop");
  step("tap reached the laptop");
  await page.click("button[title='Leave full view']");
  await page.click("button:has-text('Disconnect')");
  await page.waitForSelector("text=Back to devices");
  step("disconnected");
  step("PASS");
} catch (e) {
  await page.screenshot({ path: `${OUT}/app-failure.png` }).catch(() => undefined);
  console.log("[debug]", await page.evaluate(() => { const v = document.querySelector("video"); const s = document.querySelector(".screen")?.getBoundingClientRect();
    return JSON.stringify({ w: v?.videoWidth, t: v?.currentTime, paused: v?.paused, src: !!v?.srcObject, screen: s && [s.width, s.height], bar: document.querySelector(".remote-bar")?.textContent }); }).catch((e) => String(e)));
  step(`FAIL ${e.stack ?? e}`);
  process.exitCode = 1;
} finally {
  await browser.close();
}
