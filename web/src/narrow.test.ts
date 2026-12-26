// @vitest-environment jsdom
import { expect, test } from "vitest";
import sectionsCss from "./sections.css?raw";
import clients from "./sections/Clients.tsx?raw";
import appCss from "./App.css?raw";
import page from "../index.html?raw";
import ui from "./ui.tsx?raw";

/** Тело каждого правила с этим селектором, в порядке файла. */
const rules = (selector: string) =>
  sectionsCss
    .split("}")
    .filter(
      (part) => part.slice(0, part.indexOf("{")).trim().split("\n").at(-1)?.trim() === selector,
    )
    .map((part) => part.slice(part.indexOf("{") + 1));

// «Усть-Каменогорск» рядом отрезал у номера 2 последние цифры, а «ещё 2» — всегда (T62, круг 108).
test("список клиентов на телефоне: номер цел рядом с длинным городом", () => {
  const phone = rules(".rows.clients .cell-phone").join("");
  expect(phone).toContain("flex-wrap: wrap");
  expect(phone).toContain("white-space: normal");
  expect(rules(".rows.clients .row").join("")).toContain("minmax(0, 1fr) fit-content(40%)");
  expect(clients).toContain('formatPhone(phone.phone).replaceAll(" ", "\\u00a0")');
});

/** Правила узкого экрана: 340 — телефон в 320 px, 319 — крупный шрифт Android. */
const narrow = (css: string, width = 340) =>
  css
    .split(`@media (max-width: ${width}px) {`)
    .slice(1)
    .map((part) => part.slice(0, part.indexOf("\n}")))
    .join("\n");

// Список рос по содержимому: плитки не переходили в 1 колонку и вылезали за карточку (круг 108).
test("320 px: «Экономика клиента» и заголовок раздела не выходят за экран", () => {
  expect(rules(".price-cards").join("")).toContain("grid-template-columns: minmax(0, 1fr)");
  expect(narrow(sectionsCss)).toMatch(
    /\.card-lines tr \{\s+grid-template-columns: repeat\(2, minmax\(0, 1fr\)\)/,
  );
  expect(narrow(appCss)).toMatch(/\.topbar-title \{[^}]*white-space: normal/);
});

// Крупный шрифт в Android: Chrome увеличивает страницу, и 360 px становятся 277 (круг 135).
test("277 px: подпись меню, срок документа и номер клиента видны целиком", () => {
  const css = narrow(sectionsCss, 319);
  expect(css).toMatch(/\n {2}\.badge \{[^}]*white-space: normal/);
  expect(css).toMatch(/\.free-leads \.give-to \{[^}]*flex: 1 1 100%/);
  expect(css).toMatch(/\.rows\.clients \.cell-phone \{[^}]*grid-column: 1 \/ -1/);
  expect(css).toMatch(/\.rows\.clients \.cell-city \{[^}]*grid-row: 3/);
  expect(css).toMatch(/\.modal-head h2 \{[^}]*font-size: var\(--t-l\)/);
  expect(narrow(appCss, 319)).toMatch(/\.tabbar button \{[^}]*font-size: 10px/);
  // «Опубликовать» рядом с «Сохранить» выходила за свой край: главная встаёт своей строкой.
  expect(css).toMatch(/not\(\.icon-only\)\) > \.primary \{\s+flex: 1 1 100%/);
  // Перенос в метке — между словами: «Черновик» не рвётся по буквам.
  expect(css).toMatch(/\n {2}\.badge \{[^}]*overflow-wrap: break-word/);
  // Страницу можно увеличить пальцами: запрета в index.html нет.
  expect(page).not.toMatch(/user-scalable|maximum-scale/);
});

/** Отборы всех правил, где текст стоит в 1 строку: и общих, и внутри @media. */
const oneLine = [sectionsCss, appCss].flatMap((css) =>
  [...css.replaceAll(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .filter(([, , body]) => body.includes("white-space: nowrap"))
    .map(([, selector]) => selector.trim()),
);

// Полоса без главной кнопки держала в 1 строку всех своих детей: «CRM не ответила. Проверьте…»
// уходила за край телефона, и человек не видел, что делать (T62, круг 141).
test("отказ в полосе действий переносится, кнопка рядом стоит в 1 строку", () => {
  expect(oneLine.length).toBeGreaterThan(20);
  const bars = ["order-actions", "actions", "toolbar", "head-actions"];
  for (const main of ["", '<button class="primary">Да</button>'])
    for (const bar of bars) {
      document.body.innerHTML = `<dialog class="modal"><div class="modal-body section-head">
        <div class="${bar}">${main}<button class="ghost">Остановить</button>
        <p class="error" role="alert">Отказ</p></div></div></dialog>`;
      const fault = document.querySelector(".error")!;
      const held = oneLine.filter((selector) => fault.closest(selector));
      expect(held, `${bar} ${main}`).toEqual([]);
    }
  document.body.innerHTML = `<div class="order-actions"><button class="ghost">Нет</button></div>`;
  const button = document.querySelector("button")!;
  expect(oneLine.some((selector) => button.matches(selector))).toBe(true);
  document.body.innerHTML = "";
});

// Имя клиента и товара — данные: «…» вместо конца имени прячет, о ком речь (T62, круг 142).
test("имя видно целиком: карточка рядом с диалогом, товары сайта", () => {
  for (const selector of [".panel-head h2", ".site-product-name small"]) {
    const body = rules(selector).join("");
    expect(body, selector).toContain("overflow-wrap: anywhere");
    expect(body, selector).not.toMatch(/nowrap|ellipsis|overflow: hidden/);
  }
});

// Длинное имя занимало в шапке окна 6 строк: 2 кнопки отнимали ширину у каждой (T62, круг 142).
test("телефон: имя в шапке окна обтекает кнопки, а кнопки стоят в углу", () => {
  const phone = sectionsCss.split("@media (max-width: 860px) {").slice(1).join("\n");
  const rule = (selector: string) =>
    new RegExp(`\\n  ${selector.replace(/[.()*+?>[\]:]/g, "\\$&")} \\{([^}]*)\\}`).exec(
      phone,
    )?.[1] ?? "";
  expect(rule(".modal-head")).toContain("display: block");
  expect(rule(".modal-head h2::before")).toMatch(/float: right;\s+width: 52px/);
  expect(rule(".modal-head:has(> .card-link-said) h2::before")).toContain("width: 104px");
  expect(rule(".modal-head > .icon-button")).toContain("position: absolute");
  expect(rule(".modal-head > .icon-button:not(:last-child)")).toContain("+ 52px)");
  expect(ui).toMatch(/<h2 id=\{heading\}>[^]*?<CardLink[^]*?className="icon-button"/);
});

// Имя товара в 3 строки касалось верхнего и нижнего края кнопки (T62, круг 142).
test("подпись кнопки в несколько строк не касается её краёв", () => {
  expect(rules(".ghost")[0]).toContain("padding: 6px 18px");
  expect(rules(".primary.with-icon")[0]).toContain("padding: 6px 18px");
});
