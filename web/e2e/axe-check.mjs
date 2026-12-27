// Accessibility scan (axe, WCAG 2.1 AA) of every page and workspace tab, light and dark.
// Usage: node e2e/axe-check.mjs BASE_URL
import AxeBuilder from "@axe-core/playwright";
import { chromium } from "playwright";

const base = process.argv[2] || "http://127.0.0.1:4490";
const vids = await (await fetch(base + "/api/videos")).json();
const clip = vids.find((v) => v.synthetic?.scene === "crossing")?.id;
const pages = ["/", "/benchmark", "/exports", "/about", ...(clip ? [`/clip/${clip}`] : [])];
const tabs = ["Lines and zones", "Counts", "Label", "Score", "Compare", "Export", "Robot"];
const browser = await chromium.launch();
let bad = 0;
for (const theme of ["light", "dark"]) {
  const ctx = await browser.newContext({ colorScheme: theme, viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const scan = async (label) => {
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).exclude("video").analyze();
    for (const v of r.violations) {
      bad++;
      const nodes = v.nodes.slice(0, 4).map((n) => n.target.join(" ") + (n.any[0]?.data?.contrastRatio ? ` (${n.any[0].data.contrastRatio}:1)` : ""));
      console.log(`${theme} ${label}: ${v.id} [${v.impact}] ${nodes.join(" ; ")}`);
    }
  };
  for (const p of pages) {
    await page.goto(base + "/#" + p);
    await page.reload();
    await page.waitForTimeout(900);
    await scan(p);
    if (p.startsWith("/clip/")) {
      for (const t of tabs) {
        await page.getByRole("tab", { name: t }).click();
        await page.waitForTimeout(500);
        await scan(`${p} ${t}`);
      }
    }
  }
  await ctx.close();
}
await browser.close();
console.log(bad ? `${bad} violations` : "no violations");
process.exit(bad ? 1 : 0);
