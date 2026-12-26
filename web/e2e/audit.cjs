// Круг аудита дизайна (T62): обходит разделы и представления роли, снимает и меряет каждый экран.
// Не проба CI: снимки смотрит человек, замер — список мест, куда смотреть.
// Запуск: node e2e/audit.cjs <адрес> <почта> <файл пароля> <папка> <ширина>x<высота> [light|dark] [раздел]
// Отчёт: <папка>/<роль>-<ширина>-<тема>.json и строка на каждую находку.
const fs = require("fs");
const path = require("path");
const { openBrowser } = require("./browser.cjs");
const { blankAnswers } = require("./blank.cjs");
const { longAnswers } = require("./long.cjs");
const { measure } = require("./measure.cjs");

const [base, email, passwordFile, out, size, scheme = "light", only = ""] = process.argv.slice(2);
const [width, height] = size.split("x").map(Number);
const phone = width <= 860;
const role = email.split("@")[0].replace(/^audit-/, "");
const password = fs.readFileSync(passwordFile, "utf8").trim();

// Низ экрана: последний блок не должен остаться под нижним меню.
async function bottom(page) {
  return page.evaluate(async () => {
    const box = document.querySelector(".shell");
    const bar = document.querySelector(".tabbar");
    const main = document.querySelector("main.page");
    if (!box || !bar || !main || getComputedStyle(bar).visibility === "hidden") return null;
    box.scrollTop = box.scrollHeight;
    await new Promise((done) => setTimeout(done, 150));
    const hidden = Math.round(
      main.getBoundingClientRect().bottom - bar.getBoundingClientRect().top,
    );
    box.scrollTop = 0;
    return main.matches(".workspace") ? null : hidden;
  });
}

(async () => {
  const browser = await openBrowser(phone);
  const context = await browser.newContext({
    viewport: { width, height },
    colorScheme: scheme,
    hasTouch: phone,
    locale: "ru-RU",
  });
  // AUDIT_NOW=2027-01-04T10:00:00+05:00 — браузер живёт в этом дне; сервер копии сдвигают так же.
  if (process.env.AUDIT_NOW) await context.clock.install({ time: new Date(process.env.AUDIT_NOW) });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const failures = [];
  page.on("response", (answer) => {
    if (answer.status() >= 400)
      failures.push(`${answer.status()} ${new URL(answer.url()).pathname}`);
  });
  page.on("pageerror", (error) => failures.push(`сбой экрана: ${error.message.slice(0, 120)}`));
  // AUDIT_WIDE=1 — меню развёрнуто: рабочая область уже на 144 px.
  if (process.env.AUDIT_WIDE)
    await page.addInitScript((key) => localStorage.setItem(key, "1"), process.env.AUDIT_WIDE);
  await page.goto(base);
  await page.locator("input[type=email]").fill(email);
  await page.locator("input[type=password]").fill(password);
  await page.locator("button[type=submit]").click();
  await page.locator("main.page").waitFor();
  // AUDIT_LONG=1 — длинные имена и суммы вместо коротких пробных (long.cjs).
  // AUDIT_BLANK=<файл схемы> — необязательные поля приходят пустыми (blank.cjs).
  const { AUDIT_BLANK: schema, AUDIT_LONG: long } = process.env;
  const longed = schema ? await blankAnswers(page, schema) : long ? await longAnswers(page) : null;
  failures.length = 0;
  const me = await page.evaluate(() => fetch("/api/v1/me").then((answer) => answer.json()));
  const report = [];
  // Охват: сколько представлений обход увидел в каждом разделе. Число печатается в итоге.
  const covered = [];
  const settle = async () => {
    // Данные пришли: «Загрузка…» ушла с экрана. Ждём не дольше 9 секунд — это тоже находка.
    // Экран без единого слова тоже ждёт: немой раздел обход снимал 1 раз вместо всех (круг 38).
    await page.waitForTimeout(120);
    await page
      .waitForFunction(
        (waits) => {
          const seen = document.querySelector("#root")?.innerText ?? "";
          const main = document.querySelector("main.page");
          const size = (text) => text.replace(/\s/g, "").length;
          const heads = [...(main?.querySelectorAll("h1") ?? [])].map((h) => h.innerText);
          const words = main && size(main.innerText) > size(heads.join(""));
          return words && !waits.some((wait) => seen.includes(wait));
        },
        loading,
        { timeout: 9000 },
      )
      .catch(() => failures.push("грузится дольше 9 секунд"));
    await page.waitForTimeout(320);
  };
  // Тексты экрана: у сервера разработки — исходник, у собранной копии — модуль рядом с ней.
  // Путь без «/» впереди: Git Bash превращает «/имя» в переменной в путь Windows.
  const texts = `/${process.env.AUDIT_STRINGS || "src/strings.ts"}`;
  // У раздела бывает своя фраза ожидания («Собираю прайс…»): берём все ключи loading.
  const loading = await page.evaluate(async (path) => {
    const found = [];
    const walk = (part) => {
      for (const [key, value] of Object.entries(part))
        if (key === "loading" && typeof value === "string") found.push(value);
        else if (value && typeof value === "object") walk(value);
    };
    walk((await import(path)).t);
    return found;
  }, texts);
  const names = await page.evaluate(
    async ([path, menu, who]) => {
      const { sectionName } = await import(path);
      return Object.fromEntries(menu.map((code) => [code, sectionName(code, who)]));
    },
    [texts, me.menu, me.role],
  );
  async function open(code) {
    const label = names[code];
    const direct = page
      .locator(`${phone ? ".tabbar" : ".rail .nav"} button[title="${label}"]:visible`)
      .first();
    if (await direct.count()) return direct.click();
    if (phone) {
      await page.locator(".tabbar button[aria-haspopup]").click();
      return page.locator(`.more-grid button[title="${label}"]`).click();
    }
    const groups = page.locator(".rail .nav button[data-group]");
    for (let index = 0; index < (await groups.count()); index += 1) {
      await groups.nth(index).click();
      const item = page.locator(".flyout button").filter({ hasText: label }).first();
      if (await item.count()) return item.click();
      // Развёрнутое меню: разделы группы открываются в самом меню.
      if (await direct.count()) return direct.click();
      await page.keyboard.press("Escape");
    }
    throw new Error(`нет раздела «${label}»`);
  }
  // Карточка первой строки списка: окно или диалог. Потом Esc или «Назад».
  async function card(code, view, index) {
    const row = page
      .locator(
        "main.page :is(button.row, .chat-row, .deal-card, .order-card, .rows .row button.cell-name, .prospect-row):enabled",
      )
      .first();
    if (!(await row.count()) || !(await row.isVisible())) return;
    await row.click();
    await settle();
    const isDialog = await page.locator("dialog[open]").count();
    const isChat = await page.locator(".chat.opened").count();
    if (!isDialog && !isChat) return;
    await look(code, `${view} · карточка`, `${index ?? 0}k`, false);
    if (isDialog) {
      const box = page.locator("dialog[open] .modal-body");
      const more = await box.evaluate((el) => el.scrollHeight - el.clientHeight).catch(() => 0);
      if (more > 60) {
        await box.evaluate((el) => (el.scrollTop = el.scrollHeight));
        await look(code, `${view} · карточка, низ`, `${index ?? 0}n`, false);
      }
      await page.keyboard.press("Escape");
      await page.waitForTimeout(250);
    } else if (phone) {
      await page.locator(".chat-back:visible").click();
      await page.locator(".tabbar").waitFor({ state: "visible" });
    }
  }
  async function look(code, view, index, deep = true) {
    await settle();
    const file = `${role}-${width}-${scheme}-${code}${index === undefined ? "" : `-${index}`}.png`;
    await page.screenshot({ path: path.join(out, file) });
    const seen = await page.evaluate(measure, phone);
    const under = phone && deep ? await bottom(page) : null;
    if (under !== null && under > 0)
      seen.found.push({ kind: "под меню", where: "main.page", note: under });
    report.push({ code, view, file, ...seen, failures: failures.splice(0) });
    if (deep) await card(code, view, index);
  }
  for (const code of me.menu.filter((item) => !only || only.split(",").includes(item))) {
    try {
      await open(code);
      await settle();
      // Узкое окно компьютера показывает капсулы, широкое — колонку: берём то, что видно.
      const views = page.locator(":is(.view-chips, .view-list) button:visible");
      const count = await views.count();
      covered.push(`${code} ${count}`);
      // Колонка представлений есть у каждого раздела, кроме «Сообщений» (D-166).
      if (!count && !phone && code !== "chat") failures.push("нет колонки представлений");
      if (!count) await look(code, "");
      for (let index = 0; index < count; index += 1) {
        const label = (await views.nth(index).locator("span").first().innerText()).trim();
        await views.nth(index).click();
        await look(code, label, index);
      }
    } catch (error) {
      report.push({
        code,
        view: "",
        found: [{ kind: "не открылся", where: code, note: String(error).slice(0, 900) }],
        steps: [],
        failures: [],
      });
      await page.screenshot({
        path: path.join(out, `${role}-${width}-${scheme}-${code}-fail.png`),
      });
      await page.keyboard.press("Escape");
    }
  }
  if (longed) await page.unrouteAll({ behavior: "ignoreErrors" });
  await browser.close();
  fs.writeFileSync(
    path.join(out, `${role}-${width}-${scheme}${only ? "-" + only.split(",")[0] : ""}.json`),
    JSON.stringify(report, null, 1),
  );
  const total = report.reduce((sum, item) => sum + item.found.length + item.failures.length, 0);
  console.log(`${role} ${size} ${scheme}: экранов ${report.length}, мест ${total}`);
  console.log(`представлений: ${covered.join(", ")}`);
  if (longed) console.log(`ответов с подменой: ${longed()}`);
})().catch((error) => {
  console.error(String(error).slice(0, 400));
  process.exit(1);
});
