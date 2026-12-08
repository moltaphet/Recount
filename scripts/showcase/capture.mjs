// Records the README media from the running dev server with the installed Chrome.
//
//   cd frontend && npm run dev            # the app, with VITE_RECOUNT_* in .env.local
//   cd scripts/showcase && npm install
//   node capture.mjs gif                  # docs/media/airdrop.gif from #/capture (no network)
//   node capture.mjs pages                # home, round and open-a-round screenshots
//   node capture.mjs case [roundId]       # files a real appeal with a temporary account,
//                                         # asks validators to decide (real consensus on
//                                         # Studio, several minutes) and shoots the verdict
//
//   node capture.mjs status [roundId]     # what that case's account sees now
//   node capture.mjs frame approved 1440x900 out.png   # one still of the scene, offline
//
// BASE overrides the app URL (default http://localhost:5173/).
// STATEMENT overrides the appeal text for `case` (the default fits a new wallet).
// KEYFRAMES=dir (gif only) also saves the last frame of each phase there.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer-core";
import { PNG } from "pngjs";
import gifenc from "gifenc";

const { GIFEncoder, quantize, applyPalette } = gifenc;
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const OUT = path.join(ROOT, "docs/media");
const BASE = process.env.BASE ?? "http://localhost:5173/";
const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);

async function launch(profile) {
  return puppeteer.launch({
    executablePath: CHROME,
    headless: true,
    protocolTimeout: 30 * 60000, // a consensus round can outlast the 3 min default
    ...(profile ? { userDataDir: profile } : {}),
    args: ["--enable-webgl", "--ignore-gpu-blocklist", "--hide-scrollbars"],
  });
}

async function shot(page, name, opts = {}) {
  const file = path.join(OUT, name);
  await page.screenshot({ path: file, type: "jpeg", quality: 88, ...opts });
  log("wrote", path.relative(ROOT, file));
}

async function waitText(page, text, timeout = 60000) {
  await page.waitForFunction((t) => document.body.innerText.includes(t), { timeout, polling: 1000 }, text);
}

// ---------------------------------------------------------------- GIF

// The scene runs on a stepped clock (frameloop "never"), so every frame is
// exactly 1/FPS of scene time apart. Near-square framing keeps the airdrop
// centred: the app shifts it right on wide screens to make room for copy.
const FPS = 15;
const TIMELINE = [["idle", 2.4], ["filed", 2.6], ["judging", 3.4], ["approved", 4.4]];

async function gif() {
  const browser = await launch();
  const page = await browser.newPage();
  await page.setViewport({ width: 540, height: 540, deviceScaleFactor: 1 });
  await page.goto(BASE + "#/capture", { waitUntil: "networkidle0" });
  await page.waitForFunction(() => window.__scene && window.__setPhase, { timeout: 30000 });
  await page.evaluate(() => window.__scene.step(1.5)); // let lights and the environment map settle

  const enc = GIFEncoder();
  let frames = 0;
  for (const [phase, seconds] of TIMELINE) {
    await page.evaluate((p) => window.__setPhase(p), phase);
    await sleep(50); // React commits the new phase before the next step
    for (let i = 0; i < Math.round(seconds * FPS); i++) {
      await page.evaluate((s) => window.__scene.step(s), 1 / FPS);
      const png = PNG.sync.read(Buffer.from(await page.screenshot({ type: "png" })));
      const palette = quantize(png.data, 256);
      enc.writeFrame(applyPalette(png.data, palette), png.width, png.height, { palette, delay: Math.round(1000 / FPS) });
      frames++;
    }
    // KEYFRAMES=dir saves each phase's last frame, to check the GIF at a glance.
    if (process.env.KEYFRAMES) await page.screenshot({ path: path.join(process.env.KEYFRAMES, `${phase}.png`) });
    log(phase, "done");
  }
  enc.finish();
  const file = path.join(OUT, "airdrop.gif");
  fs.writeFileSync(file, enc.bytes());
  log("wrote", path.relative(ROOT, file), frames, "frames", (fs.statSync(file).size / 1e6).toFixed(1), "MB");
  await browser.close();
}

// One still of the scene, no network: `frame <phase> <WxH> <out.png>`. For checking
// framing at a given window size (the app's own pages need Studio for data).
async function frame(phase, size, out) {
  const [width, height] = size.split("x").map(Number);
  const browser = await launch();
  const page = await browser.newPage();
  await page.setViewport({ width, height, deviceScaleFactor: 1 });
  await page.goto(BASE + "#/capture", { waitUntil: "networkidle0" });
  await page.waitForFunction(() => window.__scene && window.__setPhase, { timeout: 30000 });
  await page.evaluate((p) => window.__setPhase(p), phase);
  await sleep(50);
  await page.evaluate(() => window.__scene.step(8)); // long enough for the camera to settle
  await page.screenshot({ path: out });
  log("wrote", out);
  await browser.close();
}

// ---------------------------------------------------------------- pages

async function pages() {
  const browser = await launch();
  const page = await browser.newPage();
  await page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 2 });

  await page.goto(BASE + "#/", { waitUntil: "networkidle0" });
  await waitText(page, "Open rounds");
  await sleep(5000); // the parachute settles into frame
  await shot(page, "home.jpg");

  await page.goto(BASE + "#/round/2", { waitUntil: "networkidle0" });
  await waitText(page, "What validators check");
  await sleep(5000);
  await shot(page, "round.jpg");
  const rules = await page.$(".rules");
  await rules.screenshot({ path: path.join(OUT, "rules.jpg"), type: "jpeg", quality: 88 });
  log("wrote docs/media/rules.jpg");

  await page.goto(BASE + "#/new", { waitUntil: "networkidle0" });
  await waitText(page, "data provider");
  await shot(page, "open-round.jpg");
  await browser.close();
}

// ---------------------------------------------------------------- a live case

// Buttons only: after filing, the notice "Appeal filed. Ask validators to decide when
// you're ready." contains the next button's label, and clicking it does nothing.
async function clickText(page, text) {
  // A button stays disabled while the page re-reads the round, which can take a while
  // when Studio rate-limits (30 requests a minute per IP).
  await page.locator(`button::-p-text(${text})`).setTimeout(5 * 60000).click();
}

// The temporary account lives in a browser profile kept next to this script
// (git-ignored), so a rerun continues the same case wherever it stopped.
const PROFILE = path.join(path.dirname(fileURLToPath(import.meta.url)), ".profile");

async function liveCase(roundId) {
  const browser = await launch(PROFILE);
  const page = await browser.newPage();
  await page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 2 });
  page.on("console", (m) => { if (m.type() === "error" || m.type() === "warn") log("console", m.type(), m.text().slice(0, 300)); });
  page.on("requestfailed", (r) => log("request failed", r.url().slice(0, 80), r.failure()?.errorText));
  await page.goto(BASE + `#/round/${roundId}`, { waitUntil: "networkidle0" });
  await waitText(page, "What validators check");

  const panel = () => page.$eval("#case", (e) => e.innerText.replace(/\s+/g, " ").slice(-300)).catch(() => "");
  const has = (text) => page.evaluate((t) => document.body.innerText.includes(t), text);
  if (await has("Try with a temporary account")) await clickText(page, "Try with a temporary account");
  await waitText(page, "Balance on");
  await sleep(3000); // the case panel reads the account's appeal
  if (await has("Add test GEN")) {
    await clickText(page, "Add test GEN");
    await page.waitForFunction(() => !document.body.innerText.includes("Add test GEN"), { timeout: 120000, polling: 2000 });
  }
  log("account ready");

  if (await has("Your explanation")) {
    await page.locator("#case textarea").fill(
      process.env.STATEMENT ??
        "This is a new wallet. I was excluded only because it has no history; I'm one person and not part of any farming cluster.",
    );
    await clickText(page, "File appeal");
    await waitText(page, "Ask validators to decide", 600000);
    log("appeal filed");
  }
  if (await has("Ask validators to decide")) {
    await clickText(page, "Ask validators to decide");
    for (let i = 0; i < 4; i++) { await sleep(5000); log("panel:", await panel()); }
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot(page, "judging.jpg");
  }

  try {
    await page.waitForSelector(".verdict, #case .error", { timeout: 15 * 60000 });
  } catch (e) {
    log("timed out; case panel says:", await panel());
    throw e;
  }
  const failed = await page.$eval("#case .error", (e) => e.innerText).catch(() => null);
  if (failed) {
    log("no verdict:", failed);
    await browser.close();
    process.exit(2);
  }
  log("verdict");
  await sleep(6000);
  await page.evaluate(() => window.scrollTo(0, 0));
  await shot(page, "verdict-hero.jpg");
  const verdict = await page.$(".verdict");
  await verdict.evaluate((el) => el.querySelectorAll("details").forEach((d) => (d.open = true)));
  await verdict.screenshot({ path: path.join(OUT, "verdict.jpg"), type: "jpeg", quality: 88 });
  log("wrote docs/media/verdict.jpg");
  await browser.close();
}

// Prints what the live case's account sees, without changing anything.
async function status(roundId) {
  const browser = await launch(PROFILE);
  const page = await browser.newPage();
  await page.setViewport({ width: 1440, height: 900 });
  await page.goto(BASE + `#/round/${roundId}`, { waitUntil: "networkidle0" });
  await sleep(8000);
  console.log(await page.$eval("#case", (e) => e.innerText).catch(() => "(no case panel)"));
  console.log("--- docket ---");
  console.log(await page.$eval(".docket", (e) => e.innerText).catch(() => "(no docket)"));
  await browser.close();
}

const [cmd, arg] = process.argv.slice(2);
fs.mkdirSync(OUT, { recursive: true });
if (cmd === "gif") await gif();
else if (cmd === "pages") await pages();
else if (cmd === "case") await liveCase(Number(arg ?? 2));
else if (cmd === "status") await status(Number(arg ?? 2));
else if (cmd === "frame") await frame(arg, process.argv[4] ?? "1440x900", process.argv[5] ?? "frame.png");
else { console.error("usage: node capture.mjs gif | pages | case [roundId] | status [roundId]"); process.exit(1); }
