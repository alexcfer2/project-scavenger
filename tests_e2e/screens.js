// Browser check of the first run: setup, map, insight, device, dark mode, phone. Screenshots go to /out.
// Use a throwaway instance (its own data volume), never your real one: it creates an account.
//   docker run -d --name scavenger-uitest --network host --cap-drop ALL --cap-add NET_RAW --read-only --tmpfs /tmp \
//     -e SCAVENGER_PORT=8090 -v uitest:/data scavenger:latest
//   CODE=$(docker exec scavenger-uitest cat /data/setup-code)
//   docker run --rm --network host -e CODE=$CODE -v $PWD/tests_e2e:/t -v $PWD/out:/out -w /tmp \
//     mcr.microsoft.com/playwright:v1.49.1-noble sh -c "npm i -s playwright@1.49.1 && cp /t/screens.js . && node screens.js"
const { chromium, devices } = require("playwright");
(async () => {
  const code = process.env.CODE, base = process.env.BASE || "http://127.0.0.1:8090";
  const browser = await chromium.launch();
  const errors = [];
  const desk = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, colorScheme: "light" });
  const page = await desk.newPage();
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(base);
  await page.waitForSelector("#code");
  await page.screenshot({ path: "/out/1-setup.png" });
  await page.fill("#code", code); await page.click("button.primary");
  await page.fill("#name", "Test"); await page.fill("#user", "test"); await page.fill("#pw", "test-password-123");
  await page.click("button.primary");
  await page.waitForSelector(".svelte-flow__node", { timeout: 60000 });
  await page.waitForTimeout(1500);
  await page.screenshot({ path: "/out/2-home.png" });
  const insight = page.locator("button.insight").first();
  if (await insight.count()) { await insight.click(); await page.waitForTimeout(500); await page.screenshot({ path: "/out/3-insight.png" }); }
  const click = process.env.CLICK;  // name of a device to open, e.g. CLICK=OPNsense
  await (click ? page.locator(".svelte-flow__node-device", { hasText: click }) : page.locator(".svelte-flow__node-device").nth(3)).first().click();
  await page.waitForSelector(".inspector dl");
  await page.screenshot({ path: "/out/4-device.png" });
  const dark = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, colorScheme: "dark", storageState: await desk.storageState() });
  const dp = await dark.newPage(); await dp.goto(base); await dp.waitForSelector(".svelte-flow__node"); await dp.waitForTimeout(1200);
  await dp.screenshot({ path: "/out/5-dark.png" });
  const phone = await browser.newContext({ ...devices["iPhone 13"], storageState: await desk.storageState() });
  const pp = await phone.newPage(); await pp.goto(base); await pp.waitForSelector(".summary"); await pp.waitForTimeout(1200);
  await pp.screenshot({ path: "/out/6-phone.png", fullPage: false });
  console.log("console errors:", errors.length ? errors : "none");
  await browser.close();
})().catch((e) => { console.error("FAILED:", e.message); process.exit(1); });
