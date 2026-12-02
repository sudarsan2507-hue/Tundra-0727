// Captures README screenshots of every dashboard page against a live stack (started by run-browser-e2e.sh
// with E2E_SCRIPT=capture-screenshots.mjs). Output: $OUT_DIR/*.png
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const BASE = process.env.DASH_URL ?? "http://127.0.0.1:5173";
const OUT = process.env.OUT_DIR ?? ".";
const browser = await chromium.launch({ args: ["--disable-features=WebRtcHideLocalIpsWithMdns"] });
const page = await browser.newPage({ viewport: { width: 1360, height: 860 }, deviceScaleFactor: 1.5 });
const shot = async (name) => { await page.waitForTimeout(400); await page.screenshot({ path: `${OUT}/${name}.png` }); console.log("[shot]", name); };
try {
  await page.goto(BASE);
  await page.fill("input[autocomplete=username]", "admin");
  await page.fill("input[type=password]", "admin-password-123");
  await shot("login");
  await page.click("button:has-text('Sign in')");
  await page.waitForSelector("text=Registered devices");

  await page.click(".nav >> text=Pair device");
  await page.fill("input[placeholder^='Label']", "Old Pixel phone");
  await page.click("button:has-text('Generate pairing QR')");
  await page.waitForSelector(".qr canvas");
  await shot("pairing-qr");

  await page.click(".nav >> text=Devices");
  await page.waitForSelector("td >> text=online");
  await shot("devices");
  await page.click("a:has-text('Simulator')");
  await page.waitForSelector("text=Owner-enabled capabilities");
  await page.click("button:has-text('Start remote session')");
  await page.waitForURL(/\/sessions\//);
  await page.waitForSelector(".badge:has-text('active')");
  await page.click("button:has-text('Start screen view')");
  await page.waitForFunction(() => { const v = document.querySelector("video"); return v && v.videoWidth > 0 && v.currentTime > 0.5; }, null, { timeout: 30000 });
  await page.waitForSelector(".stats >> text=fps");
  await page.waitForTimeout(2500);
  await page.click("button:has-text('Refresh device info')");
  await page.waitForSelector("pre.json");
  await shot("remote-session");

  await page.click("button:has-text('Disconnect')");
  await page.waitForSelector("text=Session ended by host");
  await page.click("a:has-text('Simulator')");
  await page.waitForSelector("text=Session history");
  await shot("device-detail");

  await page.click(".nav >> text=Dashboard");
  await page.waitForSelector("text=Recent activity");
  await shot("dashboard");
  await page.click(".nav >> text=Audit log");
  await page.waitForSelector("td >> text=session.ended");
  await shot("audit-log");
  console.log("[e2e] PASS");
} catch (e) {
  await page.screenshot({ path: `${OUT}/failure.png` }).catch(() => {});
  console.error("[e2e] FAIL", e); process.exitCode = 1;
} finally { await browser.close(); }
