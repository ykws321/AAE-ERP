// Сторож окон (T62, круг 21): ошибка — красная строка общего вида, главная кнопка — последняя.
import { describe, expect, it } from "vitest";

const files = import.meta.glob<string>(["./sections/*.tsx", "./App.tsx", "./ui.tsx"], {
  query: "?raw",
  import: "default",
  eager: true,
});

// Строка role="alert" без класса error — серая: человек не видит, что действие не прошло.
function grayAlerts(text: string): string[] {
  return [...text.matchAll(/<p\b[^>]*role="alert"[^>]*>/g)]
    .map(([tag]) => tag)
    .filter((tag) => !/className="[^"]*\berror\b/.test(tag) && !tag.includes('"error"'));
}

// Кнопки 1 полосы .actions по порядку: главная стоит последней, справа.
function mainNotLast(text: string): string[] {
  const found: string[] = [];
  for (const bar of text.matchAll(/^( *)<div className="actions">\n([\s\S]*?)^\1<\/div>/gm)) {
    const kinds = [
      ...bar[2].matchAll(/<(?:button|a)\b[^>]*?className=(?:"([^"]*)"|\{([^}]*)\})/g),
    ].map((match) => match[1] ?? match[2]);
    const main = kinds.findIndex((kind) => /\bprimary\b/.test(kind) && !/\bghost\b/.test(kind));
    if (main >= 0 && main !== kinds.length - 1) found.push(kinds.join(" | "));
  }
  return found;
}

// Строка итога шага, собранная в экране: note, notice, result или «Сохранено».
const ownNotes = (text: string): number =>
  text.match(/<p[^>]*role="status"[^>]*>\s*\{(?:note|notice|result|\w+\.saved)\}/g)?.length ?? 0;

// Главная кнопка формы вне полосы .actions: «Сохранить» вставала слева и раньше «Отмены» (круг 42).
function loose(text: string): number {
  const bars = [...text.matchAll(/^( *)<div className="actions">\n[\s\S]*?^\1<\/div>/gm)];
  const inside = (at: number) =>
    bars.some((bar) => at > bar.index && at < bar.index + bar[0].length);
  return [...text.matchAll(/<button\b(?:[^>]|=>)*>/g)].filter(
    (tag) =>
      /className="primary/.test(tag[0]) && /type="submit"/.test(tag[0]) && !inside(tag.index),
  ).length;
}

describe("проверка сторожа на плохом входе", () => {
  it("серая ошибка поймана, красная пропущена", () => {
    expect(grayAlerts('<p className="form-hint msg-problem" role="alert">')).toHaveLength(1);
    expect(grayAlerts('<p className="error" role="alert">')).toEqual([]);
    expect(
      grayAlerts('<p className={note.ok ? "ok" : "error"} role={x}>\n<p role="alert">'),
    ).toHaveLength(1);
  });

  it("главная кнопка слева поймана, справа пропущена", () => {
    const save = '  <button\n    className="primary"\n    type="button"\n  >Да</button>\n';
    const back = '  <button className="ghost" type="button">Назад</button>\n';
    const bar = (inside: string) => `<div className="actions">\n${inside}</div>`;
    expect(mainNotLast(bar(save + back))).toEqual(["primary | ghost"]);
    expect(mainNotLast(bar(back + save))).toEqual([]);
    expect(mainNotLast(bar(back + back))).toEqual([]);
  });

  it("главная кнопка формы вне полосы поймана", () => {
    const save = '  <button\n    className="primary compact"\n    type="submit"\n  >Да</button>\n';
    expect(loose(`<span className="pair-buttons">\n${save}</span>`)).toBe(1);
    expect(loose(`<div className="actions">\n${save}</div>\n${save}`)).toBe(1);
    expect(loose(`<div className="actions">\n${save}</div>`)).toBe(0);
  });
});

describe("окна CRM", () => {
  const all = Object.entries(files);

  it("прочитаны все разделы", () => {
    expect(all.length).toBeGreaterThan(60);
    const bars = all.reduce(
      (sum, [, text]) => sum + text.split('className="actions"').length - 1,
      0,
    );
    expect(bars).toBeGreaterThan(50);
  });

  it("ошибка — красная строка", () => {
    expect(all.flatMap(([name, text]) => grayAlerts(text).map((tag) => `${name}: ${tag}`))).toEqual(
      [],
    );
  });

  // Ответ на «Сохранить» стоял ниже края длинного окна плана: человек нажимал ещё раз (круг 77).
  // NoteLine сама показывает строку над полосой кнопок.
  it("итог шага показывает NoteLine, а не своя строка", () => {
    expect(ownNotes('<p className="muted" role="status">\n  {note}\n</p>')).toBe(1);
    expect(ownNotes('<p role="status">{s.saved}</p>')).toBe(1);
    expect(ownNotes('<p className="alert-line" role="status">\n  {t.off}\n</p>')).toBe(0);
    // Объявление над лентой чата; итог поиска пар и загрузки файла стоит сразу под своей кнопкой.
    const near = ["./sections/Chat.tsx", "./sections/Pairs.tsx", "./sections/PriceCheck.tsx"];
    expect(all.filter(([, text]) => ownNotes(text) > 0).map(([name]) => name)).toEqual(near);
  });

  // Экран входа и первого запуска — 1 столбец; код из приложения, чат пробы и срок оплаты — 1 строка
  // «поле и кнопка».
  const alone: Record<string, number> = {
    "./App.tsx": 3,
    "./sections/Payments.tsx": 1,
    "./sections/SecondFactor.tsx": 1,
    "./sections/Setup.tsx": 1,
    "./sections/Site.tsx": 1,
  };

  it("главная кнопка формы стоит в полосе .actions", () => {
    const found = all.map(([name, text]) => [name, loose(text)] as const).filter(([, n]) => n > 0);
    expect(Object.fromEntries(found)).toEqual(alone);
  });

  // Ряд кнопок в карточке идёт слева направо, главная первая: это не полоса окна.
  const rows = ["./sections/DraftPanel.tsx", "./sections/Numbers.tsx"];

  it("главная кнопка полосы стоит последней", () => {
    for (const name of rows) expect(mainNotLast(files[name]), name).toHaveLength(1);
    expect(
      all.flatMap(([name, text]) =>
        (rows.includes(name) ? [] : mainNotLast(text)).map((bar) => `${name}: ${bar}`),
      ),
    ).toEqual([]);
  });
});

// Окно заказа и карточка клиента открываются и из раздела, и поверх него — вне .page. Правило
// абзаца только для .page давало 1 окну 2 вида: отступы и цвет зависели от места открытия.
describe("вид окна не зависит от места, откуда его открыли", () => {
  const styles = Object.values(
    import.meta.glob<string>(["./App.css", "./sections.css"], {
      query: "?raw",
      import: "default",
      eager: true,
    }),
  ).join("\n");
  const pageOnly = (css: string) =>
    [...css.matchAll(/^[^\n{}]*\.page\)? (?:\.form > )?p\b[^\n{]*\{/gm)].map(([line]) => line);

  it("сторож ловит правило абзаца только для раздела", () => {
    expect(pageOnly(":where(.page) p {\n")).toHaveLength(1);
    expect(pageOnly(".page p.error {\n")).toHaveLength(1);
    expect(pageOnly(":where(.page, .modal) p {\n")).toEqual([]);
  });

  // Имя строки таблицы прилипает (z-index 2): оно ложилось поверх кнопок окна (круг 98).
  it("полоса кнопок окна лежит выше прилипших ячеек таблицы", () => {
    const layer = (selector: string) => {
      const at = styles.indexOf(`\n${selector} {\n  position: sticky`);
      const found = /z-index: (\d+)/.exec(styles.slice(at, styles.indexOf("}", at)));
      expect(at, selector).toBeGreaterThan(-1);
      return Number(found?.[1]);
    };
    const cells = [...styles.matchAll(/^ *\.report-table[^{]*\{[^}]*z-index: (\d+)/gm)];
    const top = Math.max(...cells.map((rule) => Number(rule[1])));
    expect(cells.length).toBeGreaterThan(1);
    expect(layer(".modal .actions")).toBeGreaterThan(top);
    expect(layer(".order-actions")).toBeGreaterThan(top);
  });

  // Кнопка Excel стоит справа от подсказки, а предупреждение об обмене — уже под ней (круг 98).
  it("предупреждение раздела встаёт под кнопкой, а не рядом с ней", () => {
    const rule = /\.section-head:has\(\.slim\) ~ ([^{]*)\{\s*clear: right/.exec(styles);
    expect(rule?.[1]).toContain(".alert-line");
    expect(rule?.[1]).toContain(".error");
  });

  // «Черновик не отправлен» стоял рядом с «вернулся от РОП» (круг 98).
  it("метки пишутся с заглавной буквы", () => {
    const [rule] = /^\.badge::first-letter \{[^}]*\}/m.exec(styles) ?? [""];
    expect(rule).toContain("text-transform: uppercase");
    // Первая буква есть только у блока: метка-строка или flex осталась бы с маленькой.
    const bad = [...styles.matchAll(/^ *([^{}\n]*\.badge(?:[.:][\w-]+)*) \{([^}]*)\}/gm)].filter(
      ([, , body]) => /display: (inline|flex|inline-flex|grid)\b(?!-block)/.test(body),
    );
    expect(bad.map((item) => item[1].trim())).toEqual([]);
  });

  // Абзац уже раздела: фон прилипшей ошибки кончался на 62 знаках, рядом торчал текст под ней.
  it("прилипшая ошибка закрывает всю ширину раздела", () => {
    const [rule] = /^\.page > p\.error \{[^}]*\}/m.exec(styles) ?? [""];
    expect(rule).toContain("position: sticky");
    expect(rule).toContain("max-width: none");
  });

  // Ряд свойств выравнивает высоту ячеек: без этого значение уходило в середину пустой ячейки.
  it("значение свойства стоит сразу под подписью", () => {
    const [rule] = /^dl\.props div \{[^}]*\}/m.exec(styles) ?? [""];
    expect(rule).toContain("align-content: start");
  });

  // Абзац уже блока: кнопка строки вставала посреди блока, а не у правого края.
  it("строка дня с кнопкой занимает всю ширину блока", () => {
    const rules = styles.match(/^\.day-line \{[^}]*\}/gm) ?? [];
    expect(rules.filter((rule) => rule.includes("space-between"))).toHaveLength(1);
    expect(rules.join("\n")).toContain("max-width: none");
  });

  // Ряд ячеек выравнивает высоту: число под подписью в 2 строки вставало ниже соседних (круг 44).
  it("числа ряда «Кому уйдёт рассылка» и тексты макетов сайта стоят на 1 линии", () => {
    expect(/^\.campaign-funnel div \{[^}]*\}/m.exec(styles)?.[0]).toContain(
      "align-content: space-between",
    );
    expect(/^\.site-layout \{[^}]*\}/m.exec(styles)?.[0]).toContain("align-content: start");
  });

  // Выбор с длинным именем не уже своего текста, пока min-width: auto: «…» падала на новый ряд.
  it("длинное имя критериев сжимает выбор, а не выталкивает кнопки", () => {
    const [field] = /^\.toolbar\.fields \.compact-field \{[^}]*\}/m.exec(styles) ?? [""];
    expect(field).toContain("min-width: 0");
    expect(field).toContain("max-width: max-content");
    expect(styles).toMatch(/^\.toolbar\.fields \.compact-field select \{\s*width: 100%;/m);
    expect(/^\.search \{[^}]*\}/m.exec(styles)?.[0]).toContain("flex: 1 1 240px");
  });

  // Имя просило 260 px: на телефоне «Убрать» вставала отдельным рядом между именем и числами.
  it("«Убрать» получателя сводки стоит справа от имени", () => {
    expect(styles).toMatch(/^\.keys li\.summary-row > div:first-child \{\s*flex-basis: 160px;/m);
  });

  it("на телефоне кнопки без главной занимают весь ряд", () => {
    const phone = styles.split("@media (max-width: 860px) {").slice(1).join("\n");
    expect(phone).toMatch(
      /\.actions:not\(:has\(> \.primary\)\) > :last-child \{\s*flex: 1 1 auto;/,
    );
    expect(phone).toMatch(
      /\.modal \.toolbar > \.primary:only-child \{\s*flex: 1 1 auto;\s*justify-content: center;/,
    );
  });

  // Ноутбук с крупным масштабом: окно 1093×520. От ленты над черновиком оставалось 90 px.
  it("в невысоком окне черновик агента не забирает место у ленты", () => {
    const low = styles.split("@media (min-width: 861px) and (max-height: 679px) {")[1] ?? "";
    expect(low).toMatch(/^\s*\.draft \{\s*gap: 6px;\s*padding-block: 8px;/);
    expect(low).toMatch(/^ {2}\.draft \.actions button \{\s*min-height: 36px;/m);
    expect(/^\.draft \.actions \{[^}]*\}/m.exec(styles)?.[0]).toContain("padding-top: 0;");
  });

  it("строка о шлюзе не прижата к карточке номера", () => {
    expect(styles).toMatch(/^\.numbers \+ \.muted \{\s*margin-top: var\(--gap\);/m);
  });

  // `flex: 1` даёт кнопке ширину 0: она влезала в остаток ряда, и «Поставить на паузу» рвалась.
  it("на телефоне слова кнопки не рвутся: не вошла рядом — встаёт на новый ряд", () => {
    const phone = styles.split("@media (max-width: 860px) {").slice(1).join("\n");
    expect(phone).toMatch(/^ {2}\.actions \{\s*flex-wrap: wrap;/m);
    expect(phone).toMatch(/^ {2}\.actions \.primary \{\s*flex: 1 1 auto;/m);
    expect(phone).toMatch(/^ {2}\.site-form > \.actions > \* \{\s*flex: 1 1 auto;/m);
    // Правила ряда кнопок с нулевой основой больше нет.
    expect(phone).not.toMatch(/\.actions[^{}]*\{[^}]*flex: 1;/);
    // Значок не сжимается вместе с кнопкой.
    expect(/^\.ghost\.with-icon svg \{[^}]*\}/m.exec(styles)?.[0]).toContain("flex: none;");
  });

  it("общие правила абзаца действуют и в окнах", () => {
    expect(styles.length).toBeGreaterThan(100_000);
    expect(pageOnly(styles)).toEqual([]);
  });
});
