const { chromium } = require("playwright");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || undefined,
    args: ["--no-sandbox"]
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 960 } });
    const errors = [];
    const network = [];
    page.on("pageerror", e => errors.push(e.message));
    page.on("request", request => { if (/^https?:/.test(request.url())) network.push(request.url()); });
    await page.goto(pathToFileURL(process.argv[2]).href);
    await page.locator("#inspector").waitFor({ state: "visible" });
    assert.equal(await page.locator("#stop").textContent(), "Lap 5");
    await page.locator("#snapshot").selectOption("1");
    assert.equal(await page.locator("#delta").textContent(), "+21,400 ms");
    await page.locator("#snapshot").selectOption("4");
    assert.equal(await page.locator("#plan").isVisible(), false);
    assert.match(await page.locator("#status").textContent(), /Blocked/);
    await page.locator("#snapshot").selectOption("6");
    assert.equal(await page.locator("#laps .lap").count(), 12);
    assert.match(await page.locator("#picks").textContent(), /I1/);
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    assert.deepEqual(errors, []);
    assert.deepEqual(network, []);
    console.log("PASS: Chromium selection, conflict gating, fitted set, mobile width, offline operation.");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
