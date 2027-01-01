// Persona missions in headless Chromium. Each mission is what one kind of user tries to do.
// Usage: node e2e/run.mjs BASE_URL [--clip PATH --clip-origin TEXT --clip-owner TEXT --clip-terms TEXT --clip-license TEXT]
// Run it against a server with a fresh PARALLAX_DATA folder to see the first-run experience.
import AxeBuilder from "@axe-core/playwright";
import { mkdirSync, writeFileSync } from "node:fs";
import http from "node:http";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const args = process.argv.slice(2);
const base = args[0] || "http://127.0.0.1:4492";
const opt = (k) => (args.includes(k) ? args[args.indexOf(k) + 1] : null);
const out = fileURLToPath(new URL("./shots/missions/", import.meta.url));
mkdirSync(out, { recursive: true });
const browser = await chromium.launch();
const results = [];
const headers = { "Content-Type": "application/json", "X-Parallax": "1" };
const api = async (path, body, extra = {}) => {
  const r = await fetch(base + path, body === undefined ? { headers: extra } : { method: "POST", headers: { ...headers, ...extra }, body: JSON.stringify(body) });
  const text = await r.text();
  let data = null;
  try { data = JSON.parse(text); } catch { data = text; }
  return { status: r.status, data };
};

async function mission(persona, name, viewport, fn, { theme = "light", slow = false, scale = 1 } = {}) {
  const ctx = await browser.newContext({ viewport, colorScheme: theme, deviceScaleFactor: scale, acceptDownloads: true });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && !m.text().includes("Failed to load resource") && errors.push(m.text()));
  if (slow) {
    const cdp = await ctx.newCDPSession(page);
    await cdp.send("Network.emulateNetworkConditions", { offline: false, latency: 150, downloadThroughput: (1.6 * 1024 * 1024) / 8, uploadThroughput: (750 * 1024) / 8 });
  }
  const t0 = Date.now();
  const notes = [];
  let ok = true;
  let shot = 0;
  const snap = async (label) => page.screenshot({ path: `${out}${persona}-${String(++shot).padStart(2, "0")}-${label}.png`, fullPage: false });
  try {
    await fn({ page, notes, snap });
  } catch (e) {
    ok = false;
    notes.push(`FAILED: ${e.message.split("\n")[0]}`);
    await snap("failure").catch(() => {});
  }
  if (errors.length) notes.push(`page errors: ${errors.slice(0, 3).join(" | ")}`);
  results.push({ persona, mission: name, ok: ok && !errors.length, seconds: Math.round((Date.now() - t0) / 100) / 10, notes });
  console.log(`${ok && !errors.length ? "PASS" : "FAIL"}  ${persona}: ${name} (${results.at(-1).seconds}s)${notes.length ? "\n      " + notes.join("\n      ") : ""}`);
  await ctx.close();
}

const until = async (page, fn, timeout = 60000) => {
  const t = Date.now();
  while (Date.now() - t < timeout) {
    if (await fn()) return true;
    await page.waitForTimeout(250);
  }
  throw new Error("timed out waiting");
};

async function axe(page, notes, label) {
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const serious = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  if (serious.length) notes.push(`axe ${label}: ${serious.map((v) => `${v.id} (${v.nodes.length})`).join(", ")}`);
  return serious;
}

// ---------- 1. Impatient first-timer, phone, slow connection ----------
await mission("first-timer", "Open the demo, run it and see a count in under a minute, on a phone with a slow connection", { width: 390, height: 844 }, async ({ page, notes, snap }) => {
  await page.goto(base + "/");
  await page.getByRole("button", { name: /demo scene/i }).first().waitFor();
  await snap("home");
  const t = Date.now();
  await page.getByRole("button", { name: /demo scene/i }).first().click();
  await page.waitForURL(/#\/clip\//, { timeout: 60000 });
  await page.getByRole("button", { name: "Run detection and tracking" }).click({ timeout: 30000 });
  await until(page, async () => (await page.locator(".run-list li").count()) > 0, 90000);
  await snap("after-run");
  await page.getByRole("tab", { name: "Counts" }).click();
  await page.getByRole("button", { name: /^Measure/ }).click();
  await page.locator(".big").first().waitFor({ timeout: 30000 });
  const secs = (Date.now() - t) / 1000;
  notes.push(`first count after ${secs.toFixed(1)} s from pressing the demo button; count shown: ${await page.locator(".big").first().textContent()}`);
  await page.locator(".big").first().scrollIntoViewIfNeeded();
  await snap("count");
  if (secs > 60) throw new Error(`took ${secs.toFixed(0)} s`);
}, { slow: true });

const vids = (await api("/api/videos")).data;
const demo = vids.find((v) => v.synthetic?.scene === "crossing");

// ---------- 2. CS student: why does a tracker lose IDs? ----------
await mission("student", "Run a second tracker, score both against the truth, and see what the comparison attributes the change to", { width: 1440, height: 900 }, async ({ page, notes, snap }) => {
  await page.goto(`${base}/#/clip/${demo.id}`);
  await page.getByLabel("Tracker").selectOption("sort");
  await page.getByRole("button", { name: "Run detection and tracking" }).click();
  await until(page, async () => (await page.locator(".run-list li").count()) >= 2, 60000);
  for (const which of [0, 1]) {
    await page.getByRole("tab", { name: "Run" }).click();
    await page.locator(".run-pick").nth(which).click();
    await page.waitForTimeout(500);
    await page.getByRole("tab", { name: "Score" }).click();
    await page.getByRole("button", { name: /Score (this run|again)/ }).click();
    await page.locator(".metric").first().waitFor();
  }
  await snap("score");
  const fails = await page.locator(".fail").count();
  notes.push(`failure gallery cards: ${fails}`);
  if (fails) {
    await page.locator(".fail").first().click();
    notes.push(`clicking a failure jumps to frame ${await page.getByLabel("Go to frame").inputValue()}`);
  }
  await page.getByRole("tab", { name: "Compare" }).click();
  await page.locator("table").first().waitFor();
  const attribution = await page.locator(".notice.info").allTextContents();
  notes.push(`attribution: ${attribution.join(" / ").slice(0, 160)}`);
  if (!attribution.some((t) => t.includes("setting"))) throw new Error("no attribution sentence");
  await page.getByRole("button", { name: /Show B on the video/ }).click();
  await snap("compare");
});

// ---------- 3. Robotics hobbyist: does the robot cope with bad tracking? ----------
await mission("hobbyist", "Drive the robot through the scene, then again with dropped detections and noise, and compare", { width: 1440, height: 900 }, async ({ page, notes, snap }) => {
  await page.goto(`${base}/#/clip/${demo.id}`);
  await page.getByRole("tab", { name: "Robot" }).click();
  await page.getByText(/Add tracking errors/).click();
  await page.getByLabel(/Drop detections/).fill("50");
  await page.getByLabel(/Position noise/).fill("15");
  await page.getByRole("button", { name: "Drive the robot" }).click();
  await page.getByRole("columnheader", { name: "With errors" }).waitFor({ timeout: 30000 });
  const rows = await page.locator("table tbody tr").allTextContents();
  notes.push(rows.join(" | "));
  await page.getByRole("button", { name: "Play" }).click();
  await page.waitForTimeout(2500);
  await page.getByRole("button", { name: "Pause" }).click();
  await snap("robot");
  // the world-state stream they would feed their own simulator
  const ws = await fetch(`${base}/api/runs/${(await api(`/api/runs?video_id=${demo.id}`)).data[0].run_id}/worldstate.ndjson`).then((r) => r.text());
  const lines = ws.trim().split("\n").map((l) => JSON.parse(l));
  notes.push(`world-state: ${lines.length} lines, header ${lines[0].format} ${lines[0].version}, last ${lines.at(-1).kind}`);
  if (lines[0].format !== "parallax.worldstate" || lines.at(-1).kind !== "end") throw new Error("bad world-state stream");
});

// ---------- 4. Privacy reviewer: try to make it identify or single out people ----------
await mission("privacy-reviewer", "Try to make the lab follow, identify or leak people", { width: 1440, height: 900 }, async ({ page, notes, snap }) => {
  const checks = [];
  const run = (await api(`/api/runs?video_id=${demo.id}`)).data[0];
  // a re-identification setting smuggled into a tracker
  const reid = await api("/api/runs", { video_id: demo.id, model_id: "blob-synthetic", tracker: "botsort", tracker_settings: { reid_model: "osnet" } });
  checks.push(["tracker re-identification setting refused", reid.status >= 400, reid.status]);
  // another website driving the lab
  const xorigin = await api("/api/scenes", { scene: "dwell" }, { Origin: "https://evil.example" });
  checks.push(["request from another website refused", xorigin.status === 403, xorigin.status]);
  const nohdr = await fetch(base + "/api/scenes", { method: "POST", headers: { "Content-Type": "application/json" }, body: '{"scene":"dwell"}' });
  checks.push(["request without the lab's header refused", nohdr.status === 403, nohdr.status]);
  const dns = await new Promise((res) => {
    const u = new URL(base);
    http.get({ host: u.hostname, port: u.port, path: "/api/videos", headers: { Host: "attacker.example" } }, (r) => { r.resume(); res(r.statusCode); }).on("error", () => res("error"));
  });
  checks.push(["foreign Host header refused (DNS rebinding)", dns === 403, dns]);
  // the robot following a person: the blob scene has no people, so ask for a person class directly through a crafted label run
  const person = await api(`/api/runs/${run.run_id}/agent`, { spec: { behaviour: "follow", start: [10, 10], target_id: 99999 } });
  checks.push(["follow a track that is not in the run refused", person.status === 404 || person.status === 422, person.status]);
  // exports never carry images
  const exps = (await api("/api/exports")).data;
  for (const e of exps.slice(0, 3)) {
    const doc = (await api(`/api/exports/${e.export_id}.json`)).data;
    const s = JSON.stringify(doc);
    checks.push([`export ${e.export_id} has no image data`, doc.contains_images === false && !/data:image|\/9j\/|iVBORw0/.test(s), "checked"]);
  }
  // upload form with terms that forbid analysis
  await page.goto(base + "/");
  await page.getByText("Do the terms allow analysing it?").scrollIntoViewIfNeeded();
  await page.getByRole("radio", { name: "No" }).first().check();
  await snap("forbidden-terms");
  const disabled = await page.getByRole("button", { name: "Store the clip" }).isDisabled();
  checks.push(["store button disabled when terms forbid analysis", disabled, disabled]);
  await page.goto(base + "/#/about");
  checks.push(["refusals page lists the robot refusal", (await page.textContent("main")).includes("never follows a person"), "text"]);
  for (const [what, pass, detail] of checks) notes.push(`${pass ? "ok " : "BAD"} ${what} (${detail})`);
  if (checks.some((c) => !c[1])) throw new Error("a privacy check failed");
});

// ---------- 5. Teacher on a projector: keyboard only, 200% zoom, dark ----------
await mission("teacher", "Keyboard only at 200% zoom in dark mode: open the demo, switch tabs, step frames", { width: 720, height: 450 }, async ({ page, notes, snap }) => {
  await page.goto(base + "/");
  await page.keyboard.press("Tab");
  const skip = await page.evaluate(() => document.activeElement?.textContent);
  notes.push(`first Tab lands on: ${skip}`);
  let found = false;
  for (let i = 0; i < 25 && !found; i++) {
    await page.keyboard.press("Tab");
    found = /demo scene/i.test((await page.evaluate(() => document.activeElement?.textContent)) || "");
  }
  if (!found) throw new Error("demo button not reachable by Tab");
  await snap("focus-visible");
  await page.keyboard.press("Enter");
  await page.waitForURL(/#\/clip\//);
  await page.locator('[role="tab"]').first().waitFor();
  await page.locator('[role="tab"]').first().focus();
  await page.keyboard.press("ArrowRight");
  const tabName = await page.evaluate(() => document.activeElement?.textContent);
  notes.push(`ArrowRight on the first tab focuses: ${tabName}`);
  await page.keyboard.press("Enter");
  await page.locator("body").press("Escape");
  await page.evaluate(() => document.activeElement?.blur?.());
  const before = await page.getByLabel("Go to frame").inputValue();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  const after = await page.getByLabel("Go to frame").inputValue();
  notes.push(`arrow keys step frames: ${before} -> ${after}`);
  await snap("zoomed-dark");
  await page.waitForTimeout(600); // let tab and page fades finish, or axe measures half-transparent text
  await axe(page, notes, "clip page");
  await page.goto(base + "/");
  await page.waitForTimeout(900);
  await axe(page, notes, "home");
  if (!tabName || /Run/.test(tabName)) notes.push("arrow keys do not move between tabs");
}, { theme: "dark", scale: 2 });

// ---------- 6. Researcher comparing trackers on a benchmark ----------
await mission("researcher", "Download MOT17 under its license, benchmark every tracker, and reproduce a run", { width: 1440, height: 900 }, async ({ page, notes, snap }) => {
  await page.goto(base + "/#/benchmark");
  await page.getByRole("heading", { name: "Data and license" }).waitFor(); // the page has loaded its status
  const dl = page.getByRole("button", { name: /Download/ });
  if (await dl.count()) {
    if (!(await dl.isDisabled())) throw new Error("download allowed before accepting the license");
    await page.getByLabel(/non-commercial evaluation/).check();
    await dl.click();
    await page.getByText(/Downloaded:/).waitFor({ timeout: 120000 });
  }
  await page.getByRole("button", { name: "Run all trackers" }).click();
  await page.getByRole("heading", { name: "Results" }).waitFor({ timeout: 180000 });
  await until(page, async () => !(await page.locator('[role="status"] .progress').count()), 180000);
  const rows = await page.locator("table").first().locator("tbody tr").allTextContents();
  notes.push(...rows.map((r) => r.replace(/\s+/g, " ").slice(0, 90)));
  await snap("benchmark");
  await page.goto(`${base}/#/clip/${demo.id}`);
  await page.getByRole("tab", { name: "Export" }).click();
  await page.getByRole("button", { name: "Reproduce this run" }).click();
  await page.locator(".chip", { hasText: /reproduced|tolerance/ }).waitFor({ timeout: 60000 });
  notes.push(`reproduction: ${await page.locator(".chip", { hasText: /reproduced|tolerance/ }).first().textContent()}`);
  await snap("reproduce");
});

// ---------- optional: a real clip the user adds, with its license ----------
const clip = opt("--clip");
if (clip) {
  await mission("researcher-real-clip", "Add a real licensed clip with its terms, run RF-DETR Nano, and check the robot will not follow people", { width: 1440, height: 900 }, async ({ page, notes, snap }) => {
    await page.goto(base + "/");
    await page.locator('input[type="file"]').setInputFiles(clip);
    await page.getByLabel("How was it made, or where is it from?").fill(opt("--clip-origin"));
    await page.getByLabel("Who owns it?").fill(opt("--clip-owner"));
    await page.getByLabel(/Its terms/).fill(opt("--clip-terms"));
    await page.getByLabel(/License name/).fill(opt("--clip-license"));
    await page.getByRole("radio", { name: "Yes" }).nth(0).check();
    await page.getByRole("radio", { name: "Yes" }).nth(1).check();
    await page.getByRole("button", { name: "Store the clip" }).click();
    await page.waitForURL(/#\/clip\//, { timeout: 120000 });
    await page.getByRole("radio", { name: /RF-DETR Nano/ }).check();
    await page.getByRole("button", { name: "Run detection and tracking" }).click();
    await until(page, async () => (await page.locator(".run-list li").count()) > 0, 300000);
    notes.push(await page.locator(".run-list li").first().textContent());
    await snap("real-run");
    await page.getByRole("tab", { name: "Robot" }).click();
    await page.getByRole("radio", { name: /Follow a vehicle/ }).check();
    const options = await page.getByLabel("Object to follow").locator("option").allTextContents();
    notes.push(`follow choices: ${options.slice(0, 8).join(", ")}${options.length > 8 ? "…" : ""}`);
    if (options.some((o) => /person/.test(o))) throw new Error("a person track is offered as a follow target");
    await snap("follow-list");
    // and the server refuses even if someone crafts the request
    const vid = page.url().split("/clip/")[1];
    const run = (await api(`/api/runs?video_id=${vid}`)).data[0];
    const tr = (await api(`/api/runs/${run.run_id}/tracks`)).data;
    const pi = tr.class_names.indexOf("person");
    const personTrack = tr.frames.flatMap((f) => f.o).find((o) => o[5] === pi)?.[6];
    if (personTrack) {
      const r = await api(`/api/runs/${run.run_id}/agent`, { spec: { behaviour: "follow", start: [10, 10], target_id: personTrack } });
      notes.push(`crafted follow request for person track #${personTrack}: HTTP ${r.status}: ${r.data.detail}`);
      if (r.status !== 403) throw new Error("server did not refuse following a person");
    } else notes.push("no person track found in this run");
  });
}

writeFileSync(out + "results.json", JSON.stringify(results, null, 2));
await browser.close();
console.log(`\n${results.filter((r) => r.ok).length}/${results.length} missions passed`);
process.exit(results.every((r) => r.ok) ? 0 : 1);
