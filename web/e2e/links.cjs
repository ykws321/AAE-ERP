// Связи экранов (T62): обход нажимает каждую ссылку, плитку и первую карточку каждого
// представления, смотрит, что экран изменился, и возвращается «Назад» (D-201). Внутри окна —
// то же для его ссылок. Кнопки, которые пишут данные, не нажимает: список слов — SAFE.
// node e2e/links.cjs <адрес> <почта> <файл пароля> [ШxВ]
const { openBrowser, watchAnswers } = require("./browser.cjs");
const fs = require("fs");
const [base, email, secret, size = "1440x900"] = process.argv.slice(2);
const [width, height] = size.split("x").map(Number);
const phone = width <= 860;
const SAFE =
  "^(Открыть( [«»А-Яа-яё ]+)?|№ ?\\d+|Заказ № ?\\d+|Карточка клиента|Диалог|Ещё \\d+.*|\\d+)$";
const LINK = "client-name|day-more|kpi|tile";
const CARD = "(^| )(order-card|deal-card|row)( |$)";

(async () => {
  const browser = await openBrowser(phone);
  const page = await (
    await browser.newContext({ viewport: { width, height }, locale: "ru-RU" })
  ).newPage();
  const calm = watchAnswers(page);
  page.setDefaultTimeout(8000);
  const crashes = [];
  page.on("pageerror", (error) => crashes.push(error.message));
  await page.goto(base);
  await page.locator("input[type=email]").fill(email);
  await page.locator("input[type=password]").fill(fs.readFileSync(secret, "utf8").trim());
  await page.locator("button[type=submit]").click();
  await page.locator("main.page").waitFor();
  const me = await page.evaluate(() => fetch("/api/v1/me").then((answer) => answer.json()));

  // Что на экране: адрес, число окон, заголовок и начало верхнего окна, раскрытые строки.
  const state = () =>
    page.evaluate(() => {
      const open = [...document.querySelectorAll("dialog[open]")];
      const top = open.at(-1) ?? document.querySelector("main.page");
      return JSON.stringify({
        hash: location.hash,
        windows: open.length,
        title: top?.querySelector("h1,h2")?.textContent ?? "",
        parts: open.length
          ? [...top.querySelectorAll("h3,dt")].slice(0, 4).map((part) => part.textContent)
          : [],
        rows: /ещё/i.test(document.querySelector("main.page")?.textContent ?? "")
          ? document.querySelectorAll("main.page button").length
          : 0,
        unfolded: document.querySelectorAll("main.page [aria-expanded=true]").length,
      });
    });
  const settle = () => calm(350);
  const open = async (hash) => {
    await page.goto(`${base}?r=${Math.random()}${hash}`);
    await page.locator("main.page h1").first().waitFor({ state: "attached" });
    await settle();
  };
  const buttons = (inWindow) =>
    page.evaluate(
      ([deep, safe, link, card]) => {
        const root = deep
          ? [...document.querySelectorAll("dialog[open]")].at(-1)
          : document.querySelector("main.page");
        return [...root.querySelectorAll("button")]
          .map((button, index) => ({
            index,
            text: (button.textContent ?? "").trim().replace(/\s+/g, " "),
            kind: button.className,
            place: button.closest("section,li,article,tr")?.className ?? "",
            on: button.offsetParent !== null && !button.disabled,
            card: !deep && new RegExp(card).test(button.className),
          }))
          .filter(
            (one) =>
              one.on &&
              (one.card || new RegExp(safe).test(one.text) || new RegExp(link).test(one.kind)),
          );
      },
      [inWindow, SAFE, LINK, CARD],
    );
  const press = async (inWindow, index) => {
    await page.evaluate(
      ([deep, at]) => {
        const root = deep
          ? [...document.querySelectorAll("dialog[open]")].at(-1)
          : document.querySelector("main.page");
        [...root.querySelectorAll("button")][at].click();
      },
      [inWindow, index],
    );
    await settle();
  };
  const back = async () => {
    await page.goBack();
    await settle();
  };

  const places = new Set();
  const bad = [];
  for (const section of me.menu) {
    await open(`#/${section}`);
    const hash = () => page.evaluate(() => location.hash);
    if (!(await hash()).startsWith(`#/${section}`)) bad.push(`раздел ${section} не открылся`);
    places.add(await hash());
    const views = page.locator(":is(.view-chips, .view-list) button:visible");
    for (let at = 0; at < (await views.count()); at += 1) {
      await views.nth(at).click();
      await page.waitForTimeout(250);
      places.add(await hash());
    }
  }

  // Одинаковые ссылки одного списка ведут одинаково: нажимаем первую.
  const sort = (one) =>
    one.card ? "карточка" : `${one.kind}|${one.place}|${one.text.replace(/\d+|«.*»/g, "N")}`;
  const seen = new Set();
  const fresh = (key) => !seen.has(key) && Boolean(seen.add(key));
  let pressed = 0;
  for (const place of places) {
    await open(place);
    for (const one of await buttons(false)) {
      if (!fresh(`${place}|${sort(one)}`)) continue;
      const before = await state();
      await press(false, one.index);
      pressed += 1;
      const after = await state();
      if (after === before) {
        bad.push(`${place} «${one.text}»: экран не изменился`);
        continue;
      }
      // «Показать ещё 77» добавляет строки в тот же список: возвращаться некуда.
      if (JSON.parse(after).rows > JSON.parse(before).rows && /ещё/i.test(one.text)) continue;
      const { windows, title, unfolded } = JSON.parse(after);
      if (unfolded > JSON.parse(before).unfolded) {
        await press(false, one.index);
        continue;
      }
      for (const inner of windows ? await buttons(true) : []) {
        if (!fresh(`окно ${title.replace(/\d+/g, "N").split(/[:·]/)[0]}|${sort(inner)}`)) continue;
        await press(true, inner.index);
        pressed += 1;
        if ((await state()) === after) {
          bad.push(`${place}, окно «${title}», «${inner.text}»: экран не изменился`);
          continue;
        }
        await back();
        if ((await state()) !== after) {
          bad.push(`${place}, окно «${title}», «${inner.text}»: «Назад» вернул не туда`);
          break;
        }
      }
      if ((await state()) !== before) await back();
      if ((await state()) !== before) {
        bad.push(`${place} «${one.text}»: «Назад» вернул не туда`);
        await open(place);
      }
    }
  }
  console.log(
    `${email} ${size}: представлений ${places.size}, нажато ${pressed}, плохо ${bad.length}, сбоев ${crashes.length}`,
  );
  for (const line of [...bad, ...crashes]) console.log("НЕТ", line);
  await browser.close();
  process.exitCode = bad.length + crashes.length || pressed === 0 ? 1 : 0;
})();
