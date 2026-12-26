// Headless screenshots of the main screens, light and dark, desktop and phone.
// Usage: node e2e/shots.mjs [baseUrl]   (server must be running)
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

const base = process.argv[2] || "http://127.0.0.1:4490";
const out = fileURLToPath(new URL("./shots/", import.meta.url));
mkdirSync(out, { recursive: true });
const browser = await chromium.launch();
const errors = [];

async function shoot(name, path, { w = 1440, h = 900, theme = "light", act } = {}) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, colorScheme: theme, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(`${name}: ${e.message}`));
  page.on("console", (m) => m.type() === "error" && errors.push(`${name} console: ${m.text()}`));
  await page.goto(base + "/#" + path);
  await page.waitForTimeout(900);
  if (act) await act(page);
  await page.screenshot({ path: `${out}${name}.png`, fullPage: true });
  await ctx.close();
}

const vids = await (await fetch(base + "/api/videos")).json();
const crossing = vids.find((v) => v.name.includes("Crossing"))?.id;

for (const theme of ["light", "dark"]) {
  await shoot(`home-desktop-${theme}`, "/", { theme });
  await shoot(`home-phone-${theme}`, "/", { w: 390, h: 844, theme });
}
if (crossing) {
  await shoot("clip-run-desktop-light", `/clip/${crossing}`);
  await shoot("clip-run-desktop-dark", `/clip/${crossing}`, { theme: "dark" });
  await shoot("clip-run-phone-light", `/clip/${crossing}`, { w: 390, h: 844 });
  for (const tab of ["Lines and zones", "Counts", "Label", "Score", "Compare", "Export", "Robot"]) {
    await shoot(`clip-${tab.split(" ")[0].toLowerCase()}-desktop-light`, `/clip/${crossing}`, {
      act: async (p) => {
        await p.getByRole("tab", { name: tab }).click({ timeout: 5000 });
        await p.waitForTimeout(400);
        const btn = { Counts: "Measure", Score: "Score this run" }[tab];
        if (btn) {
          const b = p.getByRole("button", { name: btn, exact: false }).first();
          if (await b.isEnabled().catch(() => false)) await b.click();
          await p.waitForTimeout(1500);
        }
      },
    });
  }
}
for (const r of ["/benchmark", "/exports", "/about"]) await shoot(`${r.slice(1)}-desktop-light`, r);
await shoot("about-desktop-dark", "/about", { theme: "dark" });
await browser.close();
console.log(errors.length ? "ERRORS:\n" + errors.join("\n") : "no page errors");
