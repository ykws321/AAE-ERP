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

// Ждёт, пока страница получит все ответы API. networkidle срабатывает 1 раз за загрузку страницы:
// после нажатия он не ждёт ничего, и обход жал кнопку, пока карточка ещё грузилась (круг 45).
// Не дождались за 15 секунд — обход говорит об этом сам: молчание выглядело бы как успех.
function watchAnswers(page) {
  const waiting = new Set();
  page.on("request", (one) => one.url().includes("/api/") && waiting.add(one));
  for (const end of ["requestfinished", "requestfailed"])
    page.on(end, (one) => waiting.delete(one));
  return async (pause = 300) => {
    const limit = Date.now() + 15000;
    // Ответ рисует блок, а блок просит своё: тишина считается, только если держится 150 мс.
    for (let calm = 0; calm < 3; calm = waiting.size ? 0 : calm + 1) {
      if (Date.now() > limit) {
        console.log("ОТВЕТА НЕТ 15 с:", [...waiting].map((one) => one.url()).join(" "));
        waiting.clear();
        break;
      }
      await page.waitForTimeout(50);
    }
    await page.waitForTimeout(pause);
  };
}

module.exports = { openBrowser, watchAnswers };
