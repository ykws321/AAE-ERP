// Плохая связь (T62, круг 38): что говорит экран, пока ответа нет и когда он не пришёл.
// slow — ответы идут 1,5 с: экран обязан сказать «Загрузка…». Немой экран — находка.
// fail — чтение обрывается: экран обязан показать ошибку и «Повторить» рядом с ней. «Пусто»
// вместо ошибки — находка: человек решит, что данных нет. Ошибка без кнопки — тоже.
// node e2e/net.cjs <адрес> <почта> <файл пароля> <папка> <ШxВ> <light|dark> <slow|fail> [разделы]
const fs = require("fs");
const path = require("path");
const { openBrowser } = require("./browser.cjs");

const [base, email, passwordFile, out, size, scheme, mode, only = ""] = process.argv.slice(2);
if (!["slow", "fail"].includes(mode)) throw new Error(`вид пробы: slow или fail, а не «${mode}»`);
const [width, height] = size.split("x").map(Number);
const phone = width <= 860;
const role = email.split("@")[0].replace(/^audit-/, "");
const DELAY = 1500;
const WAITS = /Загрузка|Читаю|Собираю|Ищу|Агент пишет черновик/;
const FAILS = /CRM не отвечает|Нет связи/;
// Счётчики меню, «обмен стоит» и сверку прав спрашивает оболочка в фоне: данных экрана в них нет.
const SHELL = /\/(me|chat\/unread|claims\/waiting|library\/due|exchange\/late)$/;
const ROWS =
  "main.page :is(button.row, .chat-row, .deal-card, .order-card, .rows .row button.cell-name, .prospect-row):enabled";

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const browser = await openBrowser(phone);
  const context = await browser.newContext({
    viewport: { width, height },
    colorScheme: scheme,
    hasTouch: phone,
    locale: "ru-RU",
  });
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  await page.goto(base);
  await page.locator("input[type=email]").fill(email);
  await page.locator("input[type=password]").fill(fs.readFileSync(passwordFile, "utf8").trim());
  await page.locator("button[type=submit]").click();
  await page.locator("main.page").waitFor();
  const me = await page.evaluate(() => fetch("/api/v1/me").then((answer) => answer.json()));

  let on = false;
  const going = new Set();
  const cut = new Set();
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    if (!on || request.method() !== "GET") return route.continue();
    const address = new URL(request.url()).pathname;
    if (mode === "fail") {
      if (!SHELL.test(address)) cut.add(address);
      return route.abort();
    }
    const mark = { address };
    going.add(mark);
    await new Promise((done) => setTimeout(done, DELAY));
    await route.continue().catch(() => {});
    setTimeout(() => going.delete(mark), 60);
  });
  const text = (where) =>
    page.evaluate(
      (places) => [...document.querySelectorAll(places)].at(-1)?.innerText ?? "",
      where,
    );

  let seen = 0;
  const bad = [];
  const say = async (name, note, image, kind = mode === "slow" ? "НЕМОЙ" : "БЕЗ ОШИБКИ") => {
    const file = `${mode}-${role}-${width}-${name.replace(/[^\p{L}\p{N}]+/gu, "_")}.png`;
    fs.writeFileSync(path.join(out, file), image);
    bad.push(name);
    console.log(`${kind} ${name}: ${note}`);
  };

  // Полсекунды подряд запрос идёт, а слова ожидания нет. Экран потом вырос — он молчал зря.
  async function slow(where, name) {
    let quiet = 0;
    let early = null;
    for (let step = 0; step < 60; step += 1) {
      await page.waitForTimeout(200);
      if (!going.size) {
        if (step > 4) break;
        quiet = 0;
        continue;
      }
      const now = await text(where);
      quiet = WAITS.test(now) ? 0 : quiet + 1;
      if (quiet === 3 && !early)
        early = {
          size: now.length,
          image: await page.screenshot(),
          asked: [...new Set([...going].map((mark) => mark.address))],
        };
    }
    on = false;
    await page.waitForTimeout(400);
    const late = (await text(where)).length;
    if (early && Math.abs(late - early.size) > 25)
      await say(
        name,
        `${early.size} → ${late} знаков; ждал ${early.asked.join(", ")}`,
        early.image,
      );
  }

  // Чтение повторяется само 2 раза за 2 секунды, потом экран показывает ошибку.
  async function fail(where, name) {
    await page.waitForTimeout(3200);
    const now = await text(where);
    if (cut.size && !FAILS.test(now))
      await say(
        name,
        `оборвано ${[...cut].join(", ")}; на экране: ${now.replace(/\s+/g, " ").slice(0, 160)}`,
        await page.screenshot(),
      );
    const mute = await page.evaluate(
      ([places, fails]) =>
        [...([...document.querySelectorAll(places)].at(-1)?.querySelectorAll("p") ?? [])]
          .filter((line) => new RegExp(fails).test(line.innerText) && !line.querySelector("button"))
          .map((line) => line.innerText),
      [where, FAILS.source],
    );
    if (mute.length)
      await say(name, `строк ${mute.length}: ${mute[0]}`, await page.screenshot(), "БЕЗ ПОВТОРА");
    on = false;
  }

  async function probe(where, name, act) {
    cut.clear();
    on = true;
    await act();
    await (mode === "slow" ? slow : fail)(where, name);
    seen += 1;
  }

  for (const code of me.menu.filter((item) => !only || only.split(",").includes(item))) {
    try {
      const enter = async () => {
        await page.goto(`${base}?r=${Math.random()}#/`);
        await page.locator("main.page").waitFor();
        await page.waitForTimeout(500);
      };
      await enter();
      const go = () => page.evaluate((next) => void (location.hash = `#/${next}`), code);
      await probe("main.page", code, go);
      // После обрыва раздел открывается заново уже со связью: иначе его представлений не видно.
      if (mode === "fail") {
        await enter();
        await go();
        await page.waitForTimeout(1200);
      }
      const views = page.locator(":is(.view-chips, .view-list) button:visible");
      const count = await views.count();
      for (let index = 0; index < Math.max(count, 1); index += 1) {
        const label = count
          ? (await views.nth(index).locator("span").first().innerText()).trim()
          : "";
        if (index) await probe("main.page", `${code}/${label}`, () => views.nth(index).click());
        if (index && mode === "fail") {
          await views.nth(0).click();
          await views.nth(index).click();
          await page.waitForTimeout(900);
        }
        const row = page.locator(ROWS).first();
        if (!(await row.count()) || !(await row.isVisible())) continue;
        await probe("dialog[open], .chat.opened, main.page", `${code}/${label}/карточка`, () =>
          row.click(),
        );
        if (await page.locator("dialog[open]").count()) await page.keyboard.press("Escape");
        else if (phone && (await page.locator(".chat-back:visible").count()))
          await page.locator(".chat-back:visible").click();
        await page.waitForTimeout(300);
      }
    } catch (error) {
      on = false;
      bad.push(code);
      console.log(`СБОЙ ${code}: ${String(error).split("\n")[0]}`);
      await page.keyboard.press("Escape").catch(() => {});
    }
  }
  console.log(`${role} ${size} ${scheme} ${mode}: мест ${seen}, находок ${bad.length}`);
  await browser.close();
})().catch((error) => {
  console.error(String(error).slice(0, 400));
  process.exit(1);
});
