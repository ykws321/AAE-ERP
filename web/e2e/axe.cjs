// Доступность (T62, круг 40): axe-core на каждом экране и в первой карточке списка.
// Библиотеки нет в package.json: путь к axe.min.js называет переменная AXE_JS.
// AXE_JS=<путь> node e2e/axe.cjs <адрес> <почта> <файл пароля> <ШxВ> <light|dark> [разделы]
const fs = require("fs");
const { openBrowser } = require("./browser.cjs");

const [base, email, passwordFile, size, scheme, only = ""] = process.argv.slice(2);
const source = fs.readFileSync(process.env.AXE_JS, "utf8");
const [width, height] = size.split("x").map(Number);
const phone = width <= 860;
const role = email.split("@")[0].replace(/^audit-/, "");
const ROWS =
  "main.page :is(button.row, .chat-row, .deal-card, .order-card, .rows .row button.cell-name, .prospect-row):enabled";
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];
// 2 правила дают ложные находки, проверено клавишей Tab и пальцем:
// - прокручиваемая область без tabindex: Chrome и Firefox сами ставят на неё фокус;
// - мелкая цель: на телефоне область нажатия 44 px даёт .link::after, axe мерит сам элемент.
const SKIP = {
  "scrollable-region-focusable": { enabled: false },
  "target-size": { enabled: false },
};

(async () => {
  const browser = await openBrowser(phone);
  const context = await browser.newContext({
    viewport: { width, height },
    colorScheme: scheme,
    hasTouch: phone,
    locale: "ru-RU",
    bypassCSP: true,
  });
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  const found = new Map();
  let seen = 0;
  let passed = 0;
  let lost = 0;
  async function check(name) {
    await page.waitForTimeout(900);
    // Строка появляется плавно: цвет, измеренный посреди появления, — ложная находка (круг 102).
    // Анимация от прокрутки (столбец таблицы) идёт всегда: её не ждём (урок 585).
    await page.waitForFunction(() =>
      document.getAnimations().every((one) => {
        if (one.timeline !== document.timeline) return true;
        const endless = one.effect?.getComputedTiming().endTime === Infinity;
        return endless || one.playState !== "running";
      }),
    );
    if (!(await page.evaluate(() => "axe" in window))) await page.evaluate(source);
    const result = await page.evaluate(
      ([values, rules]) => window.axe.run(document, { runOnly: { type: "tag", values }, rules }),
      [TAGS, SKIP],
    );
    seen += 1;
    passed += result.passes.length;
    for (const rule of result.violations)
      for (const node of rule.nodes) {
        const what = node.html.replace(/\d+/g, "N").slice(0, 110);
        const key = `${rule.id} | ${node.target.join(" ").replace(/\d+/g, "N").slice(-90)}`;
        const row = found.get(key) ?? { impact: rule.impact, count: 0, places: new Set(), what };
        row.count += 1;
        row.places.add(name);
        row.why = (node.any[0] ?? node.all[0] ?? node.none[0])?.message ?? rule.help;
        found.set(key, row);
      }
  }

  await page.goto(base);
  await page.locator("input[type=email]").waitFor();
  await check("вход");
  await page.locator("input[type=email]").fill(email);
  await page.locator("input[type=password]").fill(fs.readFileSync(passwordFile, "utf8").trim());
  await page.locator("button[type=submit]").click();
  await page.locator("main.page").waitFor();
  const me = await page.evaluate(() => fetch("/api/v1/me").then((answer) => answer.json()));

  for (const code of me.menu.filter((item) => !only || only.split(",").includes(item))) {
    try {
      await page.goto(`${base}?r=${Math.random()}#/${code}`);
      await page.locator("main.page").waitFor();
      await page.waitForTimeout(900);
      const views = page.locator(":is(.view-chips, .view-list) button:visible");
      const count = await views.count();
      for (let index = 0; index < Math.max(count, 1); index += 1) {
        const label = count
          ? (await views.nth(index).locator("span").first().innerText()).trim()
          : "";
        if (index) await views.nth(index).click();
        await check(`${code}/${label}`);
        const row = page.locator(ROWS).first();
        if (!(await row.count()) || !(await row.isVisible())) continue;
        await row.click();
        await check(`${code}/${label}/карточка`);
        if (await page.locator("dialog[open]").count()) await page.keyboard.press("Escape");
        else if (phone && (await page.locator(".chat-back:visible").count()))
          await page.locator(".chat-back:visible").click();
        await page.waitForTimeout(300);
      }
    } catch (error) {
      lost += 1;
      console.log(`СБОЙ ${code}: ${String(error).split("\n")[0]}`);
    }
  }
  for (const [key, row] of [...found].sort((a, b) => b[1].places.size - a[1].places.size))
    console.log(
      `${row.impact} ${key} | мест ${row.places.size}, узлов ${row.count} | ${row.why.replace(/\s+/g, " ").slice(0, 170)} | ${[...row.places].slice(0, 2).join("; ")} | ${row.what}`,
    );
  console.log(
    `${role} ${size} ${scheme}: экранов ${seen}, правил пройдено ${passed}, видов нарушений ${found.size}, разделов не проверено ${lost}`,
  );
  await browser.close();
  if (lost) process.exitCode = 1;
})().catch((error) => {
  console.error(String(error).slice(0, 400));
  process.exit(1);
});
