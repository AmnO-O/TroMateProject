// Run with Node.js, Playwright and Chrome installed. All network responses are local fixtures.
// CHROME_PATH selects another Chromium build; SCREENSHOT_DIR saves what the member sees.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");

const html = readFileSync(join(__dirname, "../app/web/miniapp.html"), "utf8");
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
  "base64",
);

async function withPage(startParam, respond, run) {
  const path = process.env.CHROME_PATH;
  const browser = await chromium.launch({ headless: true, ...(path ? { executablePath: path } : { channel: "chrome" }) });
  try {
    const page = await browser.newPage({ viewport: { width: 420, height: 900 } });
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("pageerror", error => errors.push(String(error)));
    await page.addInitScript(() => {
      window.Telegram = { WebApp: { initData: "fake", ready() {}, expand() {} } };
    });
    await page.route("**/*", async route => {
      const url = new URL(route.request().url());
      if (url.protocol === "blob:") return route.continue();
      if (url.host !== "test.local") return route.fulfill({ body: "" });
      if (url.pathname === "/miniapp") return route.fulfill({ contentType: "text/html", body: html });
      const api = url.pathname.replace("/api/miniapp", "");
      if (api === "/session")
        return route.fulfill({ json: { user: { id: 1 }, start_param: startParam, bot_username: "b" } });
      return route.fulfill(respond(api, route.request()));
    });
    await page.goto("https://test.local/miniapp");
    await run(page);
    if (process.env.SCREENSHOT_DIR)
      await page.screenshot({ path: join(process.env.SCREENSHOT_DIR, startParam + ".png"), fullPage: true });
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

const member = (member_id, display_name, status = "ACTIVE") => ({ member_id, display_name, status });

function draftApi(calls, shareStatus = 200) {
  const draft = {
    description: "Đi chợ", total_amount: 240000, category_id: "c1", payer_name: "Hao", split_type: "EQUAL",
    receipt_attachment_id: "img", splits: [{ member_id: "a", share_amount: 120000 }, { member_id: "b", share_amount: 120000 }],
    receipt: {
      merchant: "Co.opmart", date_text: "20/12/2026", caption: "Đi chợ", total_entered: false, warnings: ["Góc bị cắt"],
      line_items: [{ description: "Thịt bò", amount: 200000, entered: false }, { description: "Rau", amount: null, entered: false }],
    },
  };
  return (api, request) => {
    if (request.method() !== "GET") calls.push([request.method(), api, request.postData()]);
    if (api === "/images/img") return { contentType: "image/png", body: PNG };
    if (api === "/rooms/current") return { json: { members: [member("a", "Hao"), member("b", "Lan"), member("x", "Cũ", "LEFT")] } };
    if (api === "/categories") return { json: { categories: [{ id: "c1", name: "Groceries" }, { id: "c2", name: "Other" }] } };
    if (api.endsWith("/share") && shareStatus !== 200)
      return { status: shareStatus, json: { detail: { message: "Bản nháp đã thay đổi." } } };
    return { json: { draft } };
  };
}

test("Receipt draft: photo beside values, corrections are marked and sent before sharing", async () => {
  const calls = [];
  await withPage("draft_d1_-100", draftApi(calls), async page => {
    await page.waitForSelector("#draft-image:not([hidden])");
    assert.match(await page.textContent("#draft-receipt"), /Co\.opmart[\s\S]*20\/12\/2026[\s\S]*Góc bị cắt/);
    assert.equal(await page.locator("#draft-splits label").count(), 2); // departed member is absent
    assert.equal(await page.locator("#draft-form .entered").count(), 0);

    await page.fill("#draft-items .item:nth-of-type(2) input[type=number]", "50000");
    assert.match(await page.textContent("#draft-sum"), /250\.000/);
    await page.fill("#draft-total", "250000");
    assert.equal(await page.textContent("#draft-sum"), "");
    assert.equal(await page.locator("#draft-form .entered").count(), 2);

    await page.selectOption("#draft-mode", "CUSTOM_AMOUNT");
    assert.equal(await page.isDisabled("#draft-share"), true);
    await page.fill("#draft-splits label:nth-of-type(1) input[type=number]", "100000");
    await page.fill("#draft-splits label:nth-of-type(2) input[type=number]", "140000");
    assert.match(await page.textContent("#draft-feedback"), /Còn thiếu 10\.000/);
    await page.fill("#draft-splits label:nth-of-type(2) input[type=number]", "150000");
    if (process.env.SCREENSHOT_DIR)
      await page.screenshot({ path: join(process.env.SCREENSHOT_DIR, "draft-edit.png"), fullPage: true });
    await page.click("#draft-share");
    await page.waitForFunction(() => document.getElementById("draft-feedback").textContent.startsWith("Đã chia sẻ"));
  });
  assert.deepEqual(calls.map(c => c[0] + " " + c[1]), ["PATCH /drafts/d1", "POST /drafts/d1/share"]);
  const edit = JSON.parse(calls.find(c => c[0] === "PATCH")[2]);
  assert.deepEqual(edit, {
    description: "Đi chợ", total_amount: 250000, category_id: "c1", split_type: "CUSTOM_AMOUNT",
    shares: { a: 100000, b: 150000 },
    line_items: [{ description: "Thịt bò", amount: 200000 }, { description: "Rau", amount: 50000 }],
  });
});

test("Receipt draft: a failed share keeps the form, cancel deletes the draft", async () => {
  const calls = [];
  await withPage("draft_d1_-100", draftApi(calls, 409), async page => {
    await page.click("#draft-share");
    await page.waitForFunction(() => document.getElementById("draft-feedback").textContent.includes("đã thay đổi"));
    assert.equal(await page.isVisible("#draft-form"), true);
    await page.click("#draft-cancel");
    await page.waitForFunction(() => document.getElementById("draft-feedback").textContent.startsWith("Đã hủy"));
  });
  assert.equal(calls.at(-1)[0], "DELETE");
});

test("Landlord invoice photo fills the UC04 form and leaves unread values empty", async () => {
  const scans = [
    { status: "UNREADABLE", billing_period: "2026-12", items: [], warnings: [], scans_remaining: 9 },
    {
      status: "PARTIAL", billing_period: "2026-12", total_amount: 5120000, warnings: ["Mờ góc"], scans_remaining: 8,
      items: [
        { description: "Tiền phòng", amount: null, category_hint: "Rent" },
        { description: "Điện", amount: 650000, category_hint: "Utilities", utility_type: "ELECTRICITY", prev_reading: 1250, curr_reading: 1380, unit_price: 5000 },
        { description: "Nước", amount: 270000, category_hint: "Utilities", utility_type: "WATER", unit_price: 100000 },
        { description: "Phí", amount: 100000, category_hint: "Other" },
        { description: "Phí", amount: 100000, category_hint: "Internet" },
      ],
    },
  ];
  const bodies = [];
  const respond = (api, request) => {
    if (api === "/bills/invoice-scan") { bodies.push(request.postData()); return { json: { scan: scans.shift() } }; }
    if (api === "/invoice") return { json: { members: { a: "A", b: "B" } } };
    return { json: { room: { name: "Demo" }, balances: [], expenses: [], transfers: [] } };
  };
  await withPage("room_-100", respond, async page => {
    await page.click("#invoice-card summary");
    await page.setInputFiles("#bill-photo", { name: "hd.png", mimeType: "image/png", buffer: PNG });
    assert.equal(await page.isVisible("#bill-image"), true);
    await page.click("#bill-scan"); // blocked until the period is chosen
    assert.equal(bodies.length, 0);
    await page.fill("[name=period]", "2026-12");
    await page.fill("[name=rent]", "123");
    await page.click("#bill-scan");
    await page.waitForFunction(() => document.getElementById("bill-result").textContent.startsWith("Không đọc được"));
    assert.equal(await page.inputValue("[name=rent]"), "123"); // typed values survive a failed read
    await page.click("#bill-scan");
    await page.waitForFunction(() => document.getElementById("bill-result").textContent.startsWith("Đã đọc"));
    assert.match(bodies[0], /name="billing_period"\r\n\r\n2026-12/);
    assert.equal(await page.inputValue("[name=rent]"), "");
    assert.equal(await page.inputValue("[name=electricity_current]"), "1380");
    assert.equal(await page.inputValue("[name=water_amount]"), "270000");
    assert.equal(await page.inputValue("[name=electricity_unit_price]"), "5000");
    assert.equal(await page.inputValue("[name=water_unit_price]"), ""); // "3 people x 100k" is no tariff
    assert.equal(await page.inputValue("[name=printed_total]"), "5120000");
    const fees = await page.$$eval("#fees fieldset", rows => rows.map(r => [r.elements[0].value, r.elements[1].value]));
    assert.deepEqual(fees, [["Phí", "100000"], ["Phí (2)", "100000"]]);
    assert.equal(await page.isVisible("#bill-share"), false);
  });
});
