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

  // Абзац уже раздела: фон прилипшей ошибки кончался на 62 знаках, рядом торчал текст под ней.
  it("прилипшая ошибка закрывает всю ширину раздела", () => {
    const [rule] = /^\.page > p\.error \{[^}]*\}/m.exec(styles) ?? [""];
    expect(rule).toContain("position: sticky");
    expect(rule).toContain("max-width: none");
  });

  it("общие правила абзаца действуют и в окнах", () => {
    expect(styles.length).toBeGreaterThan(100_000);
    expect(pageOnly(styles)).toEqual([]);
  });
});
