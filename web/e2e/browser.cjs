// Браузер обходов: настоящий Chrome с русским интерфейсом, как у сотрудников.
// Встроенный браузер Playwright пишет поля дат по-английски: «mm/dd/yyyy» уже, чем «дд.мм.гггг»,
// и обрезанная дата на снимке не видна (урок 267). На компьютере видны полосы прокрутки:
// Playwright их прячет, а у сотрудника они занимают место.
const { chromium } = require("@playwright/test");

async function openBrowser(phone = false) {
  const browser = await chromium.launch({
    channel: "chrome",
    args: ["--lang=ru"],
    ignoreDefaultArgs: phone ? [] : ["--hide-scrollbars"],
  });
  const page = await browser.newPage();
  const language = await page.evaluate(() => Intl.DateTimeFormat().resolvedOptions().locale);
  await page.close();
  if (!language.startsWith("ru")) throw new Error(`Интерфейс браузера не русский: ${language}`);
  return browser;
}

module.exports = { openBrowser };
