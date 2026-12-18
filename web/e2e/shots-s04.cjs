// Снимки раздела «Товары» (S04) в 4 видах: телефон и компьютер, светлая и тёмная тема.
// Запуск: node e2e/shots-s04.cjs <адрес> <почта> <файл пароля> <папка снимков>
const fs = require("fs");
const path = require("path");
const { chromium } = require("@playwright/test");

const [base, email, passwordFile, out, query = ""] = process.argv.slice(2);
const password = fs.readFileSync(passwordFile, "utf8").trim();
const label = "Товары";

async function open(page, phone) {
  if (!phone) {
    const button = page.locator(`.rail .nav > button[title="${label}"]:not([data-group])`);
    if (await button.count()) return button.click();
    const groups = page.locator(".rail .nav > button[data-group]");
    for (let index = 0; index < (await groups.count()); index += 1) {
      await groups.nth(index).click();
      const item = page.locator(".flyout button", { hasText: label });
      if (await item.count()) return item.click();
      await page.keyboard.press("Escape");
    }
    throw new Error("нет раздела");
  }
  const tab = page.locator(`.tabbar button[title="${label}"]`);
  if (await tab.count()) return tab.click();
  await page.locator(".tabbar button[aria-haspopup]").click();
  await page.locator(`.more-grid button[title="${label}"]`).click();
}

(async () => {
  const browser = await chromium.launch();
  const report = [];
  for (const [name, viewport, phone] of [
    ["pc", { width: 1440, height: 900 }, false],
    ["phone", { width: 390, height: 844 }, true],
    ["laptop", { width: 1024, height: 768 }, false],
    ["wide", { width: 1280, height: 800 }, false],
  ]) {
    for (const scheme of ["light", "dark"]) {
      const context = await browser.newContext({
        viewport,
        deviceScaleFactor: 2,
        colorScheme: scheme,
      });
      const page = await context.newPage();
      await page.goto(base);
      await page.locator("input[type=email]").fill(email);
      await page.locator("input[type=password]").fill(password);
      await page.locator("button[type=submit]").click();
      await page.locator("main.page").waitFor();
      await open(page, phone);
      await page.locator(".rows.products .row").first().waitFor({ timeout: 15000 });
      if (query) {
        await page.locator(".toolbar input[type=search]").fill(query);
        await page.waitForTimeout(900);
      }
      await page.waitForTimeout(400);
      const head = await page.locator(".rows.products .rows-head span").allTextContents();
      const first = await page
        .locator(".rows.products .row")
        .first()
        .locator(".cell-stock")
        .allTextContents();
      const note = await page.locator("main.page p.muted").allTextContents();
      const file = path.join(out, `s04-${name}-${scheme}.png`);
      await page.screenshot({ path: file, fullPage: false });
      report.push({ name, scheme, head, first, note });
      await context.close();
    }
  }
  await browser.close();
  console.log(JSON.stringify(report, null, 1));
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
