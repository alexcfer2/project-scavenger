// Takes the README's pictures from the demo home (demo.py). Needs Playwright; saves into $OUT.
const { chromium, devices } = require("playwright");
const URL = process.env.URL || "http://127.0.0.1:8090";
const OUT = process.env.OUT || "/out";
(async () => {
  const b = await chromium.launch();
  const enter = async (options) => {
    const p = await (await b.newContext({ deviceScaleFactor: 2, ...options })).newPage();
    p.setDefaultTimeout(20000);
    await p.goto(URL); await p.fill("#u", "demo"); await p.fill("#p", "demo-password-123"); await p.click("button.primary");
    await p.waitForSelector(".net"); await p.waitForTimeout(1500);
    return p;
  };
  for (const colorScheme of ["light", "dark"]) {
    const p = await enter({ viewport: { width: 1480, height: 820 }, colorScheme });
    await p.screenshot({ path: `${OUT}/map-${colorScheme}.png` });
    if (colorScheme === "dark") continue;
    await p.click("button:has-text('Health')"); await p.waitForSelector(".stats"); await p.waitForTimeout(800); await p.screenshot({ path: `${OUT}/health.png` });
    await p.locator(".mapbox .name", { hasText: /^camera-garage$/ }).click(); await p.waitForSelector("figure"); await p.waitForTimeout(800); await p.screenshot({ path: `${OUT}/device.png` });
    await p.click("text=Edit design"); await p.waitForSelector(".editor .svelte-flow__node-device"); await p.waitForTimeout(1200);
    await p.locator(".editor .name", { hasText: /^Rack switch$/ }).click(); await p.waitForTimeout(500); await p.screenshot({ path: `${OUT}/design.png` });
    await p.click(".editor header >> text=Cancel"); await p.click(".avatar"); await p.click("text=Connections"); await p.waitForTimeout(400); await p.screenshot({ path: `${OUT}/connections.png` });
  }
  const ph = await enter({ ...devices["iPhone 13"] });
  await ph.screenshot({ path: `${OUT}/phone.png` });
  await b.close();
})().catch((e) => { console.error("FAILED", e.message); process.exit(1); });
