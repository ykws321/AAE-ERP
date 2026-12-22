// Снимки раздела на своей копии CRM: телефон 390, ноутбук 1024 и 1280, компьютер 1440 —
// светлая и тёмная тема. Не проба CI: снимки для проверки глазами и для треда.
// Запуск: node e2e/shots.cjs <адрес> <почта> <файл пароля> <папка> <раздел> <имя> [поиск] [вид]
//   поиск — текст в поле поиска раздела; вид — подпись кнопки вида раздела («Номера»).
// Отчёт: JSON с текстом заголовков таблицы и строк .muted каждого снимка.
const fs = require("fs");
const path = require("path");
const { openBrowser } = require("./browser.cjs");

const [base, email, passwordFile, out, label, prefix, query = "", view = ""] =
  process.argv.slice(2);
const password = fs.readFileSync(passwordFile, "utf8").trim();
const SIZES = [
  ["phone", { width: 390, height: 844 }, true],
  ["laptop", { width: 1024, height: 768 }, false],
  ["wide", { width: 1280, height: 800 }, false],
  ["pc", { width: 1440, height: 900 }, false],
];

async function openSection(page, phone) {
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
    throw new Error(`нет раздела «${label}»`);
  }
  const tab = page.locator(`.tabbar button[title="${label}"]`);
  if (await tab.count()) return tab.click();
  await page.locator(".tabbar button[aria-haspopup]").click();
  await page.locator(`.more-grid button[title="${label}"]`).click();
}

async function openView(page) {
  await page.locator("main button, aside button, nav button", { hasText: view }).first().click();
}

(async () => {
  const report = [];
  for (const [name, viewport, phone] of SIZES) {
    const browser = await openBrowser(phone);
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
      await openSection(page, phone);
      if (view) await openView(page);
      await page.waitForLoadState("networkidle");
      if (query) {
        await page.locator("main.page input[type=search]").first().fill(query);
        await page.waitForTimeout(900);
      }
      await page.waitForTimeout(500);
      const head = await page.locator("main.page .rows-head span").allTextContents();
      const notes = await page.locator("main.page p.muted").allTextContents();
      const file = path.join(out, `${prefix}-${name}-${scheme}.png`);
      await page.screenshot({ path: file });
      report.push({ name, scheme, file, head, notes });
      await context.close();
    }
    await browser.close();
  }
  console.log(JSON.stringify(report, null, 1));
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
