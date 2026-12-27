// Run with Node.js, Playwright and Chrome installed. All network responses are local fixtures.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");

test("Re-check during invoice setup preserves both utility amounts", async () => {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(5000);
    await page.addInitScript(() => {
      window.Telegram = { WebApp: { initData: "fake", ready() {}, expand() {} } };
    });
    const html = readFileSync(join(__dirname, "../app/web/miniapp.html"), "utf8");
    const pending = [];
    await page.route("**/*", async route => {
      const req = route.request();
      if (!req.url().startsWith("https://test.local/")) return route.fulfill({ body: "" });
      if (req.url().endsWith("/miniapp")) return route.fulfill({ contentType: "text/html", body: html });
      if (req.url().endsWith("/invoice")) {
        if (!req.postData()) {
          pending.push(route);
          return;
        }
        return route.fulfill({ status: 422, json: { detail: "preview captured" } });
      }
      return route.fulfill({ json: { ok: true, room: {name:"Demo"}, balances: [], expenses: [],
        transfers: [], user: { id: 1 } } });
    });
    const loaded = () => page.waitForResponse(r => r.url().includes("/ledger") || r.url().endsWith("/expenses"));
    await Promise.all([loaded(), page.goto("https://test.local/miniapp")]);
    await Promise.all([loaded(), page.click("#recheck")]);
    assert.equal(pending.length, 1);
    await pending[0].fulfill({json: {members: {a:"A", b:"B"}}});
    await page.click("#invoice-card summary");
    await page.fill("[name=period]", "2026-10");
    await page.fill("[name=rent]", "4000000");
    await page.fill("[name=electricity_amount]", "650000");
    await page.fill("[name=water_amount]", "270000");
    const [request] = await Promise.all([
      page.waitForRequest(r => r.url().endsWith("/invoice")),
      page.click("#invoice-form button:not([type])"),
    ]);
    const data = request.postDataJSON();
    assert.equal(data.electricity.amount, 650000);
    assert.equal(data.water.amount, 270000);
  } finally {
    await browser.close();
  }
});
