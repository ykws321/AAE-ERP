// Окна и меню за кнопками (T62). audit.cjs открывает карточки списков, а этот обход нажимает
// каждую кнопку раздела и его окон и снимает то, что открылось: форму, меню, подтверждение,
// строку ошибки. Записи не уходят: каждый запрос, кроме чтения, обход обрывает сам. После отказа
// и ошибка, и сама кнопка должны быть на экране: иначе человек не видит, что не прошло.
// В поиск каждого окна обход печатает текст: ответ «нет доступа» значит, что окно роли открыто,
// а выбрать в нём нечего.
// node e2e/doors.cjs <адрес> <почта> <файл пароля> <папка> <ШxВ> [light|dark] [разделы]
const fs = require("fs");
const path = require("path");
const { blankAnswers } = require("./blank.cjs");
const { longAnswers } = require("./long.cjs");
const { openBrowser, watchAnswers } = require("./browser.cjs");
const { measure } = require("./measure.cjs");

const [base, email, passwordFile, out, size, scheme = "light", only = ""] = process.argv.slice(2);
const [width, height] = size.split("x").map(Number);
const phone = width <= 860;
const role = email.split("@")[0].replace(/^audit-/, "");
// Просмотр прайса и подсчёт получателей — чтение: у них длинный запрос, поэтому POST.
const READS = /\/((prices|campaigns)\/preview|login|csrf)/;
// Отметки склада без связи ждут в очереди и повторяются сами: окно пишет «Ждёт связи».
// «Прочитано» CRM шлёт сама: не ушло — диалог и акт сверки остаются непрочитанными, и список
// это показывает.
const QUEUED = /\/(orders\/\d+\/(packed|missing)|dialogs\/\d+\/read|clients\/\d+\/acts\/seen)$/;
const CARD = "(^| )(order-card|deal-card|row|chat-row|prospect-row)( |$)";
const OPEN = "dialog[open], .flyout, [role=menu]";
// Выбор и галочка вне формы пишут сразу, как кнопка; в форме они только меняют поле.
const DOORS = "button, select:not(form *), input[type=checkbox]:not(form *)";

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
  const calm = watchAnswers(page);
  page.setDefaultTimeout(8000);
  let entered = false;
  let stopped = 0;
  await page.route("**/api/**", (route) => {
    const request = route.request();
    if (!entered || request.method() === "GET" || READS.test(request.url()))
      return route.continue();
    if (!QUEUED.test(request.url())) stopped += 1;
    return route.abort();
  });
  // AUDIT_BLANK=<файл схемы> — необязательные поля приходят пустыми (blank.cjs).
  // AUDIT_LONG=1 — длинные имена и суммы (long.cjs): подпись, вопрос и отказ с ними в 1 окне.
  if (process.env.AUDIT_BLANK) await blankAnswers(page, process.env.AUDIT_BLANK);
  const longed = process.env.AUDIT_LONG ? await longAnswers(page) : null;
  // Чтение, на которое у роли нет права: кнопка или поиск есть, а данных за ними не будет.
  const closed = new Set();
  let trailNow = "";
  page.on("response", (answer) => {
    if (!entered || answer.status() !== 403) return;
    const { pathname } = new URL(answer.url());
    closed.add(`${trailNow}: ${pathname.replace("/api/v1", "").replace(/\d+/g, "N")}`);
  });
  const crashes = [];
  page.on("pageerror", (error) => crashes.push(error.message.slice(0, 160)));
  // Уход со страницы с набранным текстом спрашивает сам браузер: обход уходит.
  page.on("dialog", (dialog) => void dialog.accept());
  // Вопрос CRM «Удалить ключ?» (D-250): снимок 1 раз и ответ «да», иначе отказ за ним не виден.
  const asked = new Set();
  const agree = async () => {
    const box = page.locator("dialog.ask[open]");
    if (!(await box.count())) return;
    const title = await box.locator("h2").innerText();
    if (!asked.has(title)) {
      asked.add(title);
      const file = `${role}-${width}-${scheme}-ask-${only.split(",")[0]}-${asked.size}.png`;
      await page.screenshot({ path: path.join(out, file) });
      const found = await page.evaluate(measure, phone);
      report.push({ code: "ask", view: title, file, ...found, failures: [] });
    }
    // Окно не слышит нажатие в первые 350 мс: так оно не отвечает на двойной щелчок.
    await page.waitForTimeout(400);
    await box.locator(".actions .primary").click();
    await settle();
  };
  // Где искать кнопки: открытое меню, иначе верхнее окно, иначе страница.
  await page.addInitScript(() => {
    window.auditRoot = () =>
      [...document.querySelectorAll(".flyout, [role=menu]")].findLast((el) =>
        el.checkVisibility(),
      ) ??
      [...document.querySelectorAll("dialog[open]")].at(-1) ??
      document.querySelector("main.page");
    window.auditName = (button) =>
      (
        (button.localName === "button" ? button.textContent : "").trim() ||
        button.getAttribute("aria-label") ||
        button.title ||
        button.className
      )
        .replace(/\s+/g, " ")
        .slice(0, 60);
  });
  await page.goto(base);
  await page.locator("input[type=email]").fill(email);
  await page.locator("input[type=password]").fill(fs.readFileSync(passwordFile, "utf8").trim());
  await page.locator("button[type=submit]").click();
  await page.locator("main.page").waitFor();
  entered = true;
  const me = await page.evaluate(() => fetch("/api/v1/me").then((answer) => answer.json()));

  const settle = () => calm();
  const open = async (hash) => {
    trailNow = hash;
    await page.goto(`${base}?r=${Math.random()}${hash}`);
    await page.locator("main.page h1").first().waitFor({ state: "attached" });
    await settle();
  };
  // Что открыто: окна и меню, поля и ошибки. Разница после нажатия — повод для снимка.
  const state = () =>
    page.evaluate((layers) => {
      const seen = (el) => el.checkVisibility();
      const windows = [...document.querySelectorAll("dialog[open]")];
      const top = windows.at(-1) ?? document.querySelector("main.page");
      const fields = [...(top?.querySelectorAll("input,select,textarea") ?? [])].filter(seen);
      return {
        hash: location.hash,
        windows: windows.length,
        layers: [...document.querySelectorAll(layers)].filter(seen).length,
        title: top?.querySelector("h1,h2")?.textContent ?? "",
        fields: fields.length,
        errors: [...document.querySelectorAll("[role=alert]")].filter(seen).length,
      };
    }, OPEN);
  const buttons = () =>
    page.evaluate(
      ([card, doors]) => {
        const root = window.auditRoot();
        return [...root.querySelectorAll(doors)]
          .map((button, index) => ({
            index,
            text: window.auditName(button),
            on: button.checkVisibility() && !button.disabled,
            card: new RegExp(card).test(button.className),
          }))
          .filter((one) => one.on);
      },
      [CARD, DOORS],
    );
  // Номер кнопки верен, только пока окно не поменялось: имя сверяется, иначе берётся ближайшая
  // с тем же именем. Нет такой — обход говорит об этом: чужая кнопка дала бы чужой снимок.
  const press = async (one) => {
    const found = await page.evaluate(
      ([at, name, doors]) => {
        const all = [...window.auditRoot().querySelectorAll(doors)];
        const same = all
          .map((button, index) => ({ button, far: Math.abs(index - at) }))
          .filter(({ button }) => window.auditName(button) === name && button.checkVisibility())
          .sort((a, b) => a.far - b.far);
        const button = same[0]?.button;
        window.auditPressed = button;
        if (!button) return false;
        button.scrollIntoView({ block: "center" });
        if (button.localName !== "select") {
          button.click();
          return true;
        }
        const next = [...button.options].find((item) => !item.selected && !item.disabled);
        if (!next) return true;
        button.value = next.value;
        button.dispatchEvent(new Event("change", { bubbles: true }));
        return true;
      },
      [one.index, one.text, DOORS],
    );
    await settle();
    await agree();
    return found;
  };
  // Что ушло с экрана после отказа: строка ошибки или кнопка, которую нажали.
  const lost = () =>
    page.evaluate(() => {
      const shown = (el) => {
        const box = el.getBoundingClientRect();
        const top = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
        return Boolean(top && (el.contains(top) || top.contains(el)));
      };
      const errors = [...document.querySelectorAll("[role=alert]")].filter((el) =>
        el.checkVisibility(),
      );
      const button = window.auditPressed;
      const gone = [];
      if (!errors.some(shown)) gone.push("ошибка");
      if (button?.isConnected && button.checkVisibility() && !shown(button)) gone.push("кнопка");
      return gone.join(" и ");
    });

  // Поиск верхнего окна: слово в 3 буквы и снова пустое поле.
  const lookUp = async () => {
    const box = page.locator("dialog[open]").last();
    const field = box.locator("input[type=search]:enabled:visible").first();
    if (!(await field.count())) return;
    looked += 1;
    await field.fill("про");
    await page.waitForTimeout(400);
    await settle();
    await field.fill("");
    await page.waitForTimeout(400);
    await settle();
  };
  let looked = 0;

  const report = [];
  // Охват: сколько представлений обход увидел в каждом разделе.
  const covered = [];
  const hidden = [];
  const lostDoors = [];
  // Запись не прошла, а строки ошибки нет: человек думает, что дело сделано.
  const silent = [];
  let refused = 0;
  const seen = new Set();
  let pressed = 0;
  const shoot = async (code, trail) => {
    const file = `${role}-${width}-${scheme}-${code}-${String(report.length).padStart(3, "0")}.png`;
    await page.screenshot({ path: path.join(out, file) });
    report.push({
      code,
      view: trail,
      file,
      ...(await page.evaluate(measure, phone)),
      failures: [],
    });
    const body = page.locator("dialog[open] .modal-body").last();
    if (!(await body.count())) return;
    const rest = await body.evaluate((el) => el.scrollHeight - el.clientHeight);
    if (rest < 60) return;
    await body.evaluate((el) => (el.scrollTop = el.scrollHeight));
    await page.waitForTimeout(150);
    const low = file.replace(".png", "n.png");
    await page.screenshot({ path: path.join(out, low) });
    report.push({ code, view: `${trail}, низ`, file: low, found: [], steps: [], failures: [] });
    await body.evaluate((el) => (el.scrollTop = 0));
  };
  // Кнопки места или окна: нажать, снять новое, закрыть. back возвращает к началу.
  const walk = async (code, trail, depth, back) => {
    const start = await state();
    let first = true;
    for (const one of await buttons()) {
      const kind = one.card ? "карточка" : one.text.replace(/\d+/g, "N").replace(/«.*?»/g, "«»");
      const where = depth ? start.title.replace(/\d+/g, "N").split(/[:·]/)[0] : code;
      const key = `${where}|${one.card ? `${trail}|` : ""}${kind}`;
      if (seen.has(key) || /^(Закрыть|Выйти)/.test(one.text)) continue;
      seen.add(key);
      if (!first && JSON.stringify(await state()) !== JSON.stringify(start)) await back();
      first = false;
      const before = stopped;
      const name = `${trail} → ${one.card ? "карточка" : one.text}`;
      trailNow = name;
      // Фильтр, выбранный шагом раньше, мог убрать карточки: возврат к началу и вторая попытка.
      if (!(await press(one))) {
        await back();
        if (!(await press(one))) {
          // Кнопка не нажата — вид ещё не снят: он останется для другого места.
          lostDoors.push(`${trail} → ${one.text}`);
          seen.delete(key);
          continue;
        }
      }
      pressed += 1;
      const now = await state();
      if (stopped > before && now.errors <= start.errors) silent.push(name);
      if (now.hash !== start.hash && now.windows <= start.windows) continue;
      const grown = now.windows > start.windows;
      const changed =
        grown ||
        now.layers > start.layers ||
        now.fields !== start.fields ||
        now.errors > start.errors ||
        (now.windows === start.windows && now.title !== start.title);
      if (!changed) continue;
      if (now.errors > start.errors && !grown) {
        refused += 1;
        const gone = await lost();
        if (gone) hidden.push(`${name}: ${gone}`);
      }
      await shoot(code, name);
      if (grown) await lookUp();
      if (depth >= 2 || (!grown && now.layers <= start.layers)) continue;
      await walk(code, name, depth + 1, async () => {
        await back();
        await press(one);
      });
    }
  };

  for (const code of me.menu.filter((item) => !only || only.split(",").includes(item))) {
    await open(`#/${code}`);
    const views = page.locator(":is(.view-chips, .view-list) button:visible");
    const places = [];
    for (let at = 0; at < (await views.count()); at += 1) {
      await views.nth(at).click();
      await page.waitForTimeout(250);
      places.push(await page.evaluate(() => location.hash));
    }
    covered.push(`${code} ${places.length}`);
    for (const place of places.length ? places : [`#/${code}`]) {
      try {
        await open(place);
        await walk(code, place, 0, () => open(place));
      } catch (error) {
        console.log("НЕ ПРОЙДЕНО", place, String(error).split("\n")[0].slice(0, 200));
      }
    }
  }
  fs.writeFileSync(
    path.join(out, `${role}-${width}-${scheme}${only ? `-${only.split(",")[0]}` : ""}.json`),
    JSON.stringify(report, null, 1),
  );
  console.log(
    `${role} ${size} ${scheme} ${only}: нажато ${pressed}, снимков ${report.length}, записей остановлено ${stopped}, сбоев ${crashes.length}`,
  );
  if (covered.length) console.log(`представлений: ${covered.join(", ")}`);
  if (longed) console.log(`ответов с длинными данными: ${longed()}`);
  console.log(
    `отказов проверено ${refused}, не видно на экране ${hidden.length}, молчат ${silent.length}, вопросов ${asked.size}, поисков в окнах ${looked}, без права ${closed.size}`,
  );
  for (const line of hidden) console.log("НЕ ВИДНО", line);
  for (const line of silent) console.log("МОЛЧИТ", line);
  for (const line of closed) console.log("НЕТ ДОСТУПА", line);
  for (const line of new Set(lostDoors)) console.log("НЕ НАЙДЕНА", line);
  for (const line of new Set(crashes)) console.log("СБОЙ", line);
  await browser.close();
})().catch((error) => {
  console.error(String(error).slice(0, 400));
  process.exit(1);
});
