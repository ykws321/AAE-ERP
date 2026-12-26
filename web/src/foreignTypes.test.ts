// Тип цен 1С не в тенге (D-353, T62, круг 126): где его нельзя выбрать, экран говорит почему.
import { expect, test } from "vitest";
import css from "./sections.css?raw";

const files = import.meta.glob("./sections/*.tsx", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

// Прайс-лист и «Каталог и прайс» пишут знак валюты: там выбирают любой тип.
// «Обмен с 1С» не выбирает тип, а перечисляет все и спрашивает назначение каждого (D-336).
const ANY = ["OnecPart.tsx", "PriceWindow.tsx", "Prices.tsx"];

test("у каждого выбора типа цен есть строка о типах не в тенге", () => {
  const picks = Object.entries(files)
    .filter(([, text]) =>
      /price_types( \?\? \[\])?\)?\.map\(|price_types\.filter\(inTenge\)/.test(text),
    )
    .map(([path, text]) => [path.split("/").pop()!, text.includes("<ForeignTypes ")] as const);
  expect(
    picks
      .filter(([, told]) => !told)
      .map(([name]) => name)
      .sort(),
  ).toEqual(ANY);
  expect(
    picks
      .filter(([, told]) => told)
      .map(([name]) => name)
      .sort(),
  ).toEqual(["Console.tsx", "OrderWindow.tsx", "OrdersPart.tsx", "PriceCards.tsx", "Site.tsx"]);
});

// На «Сайте» поля стоят в 2 столбца: строка отдельным соседом вставала под адрес сайта.
test("строка стоит внутри поля с типом цен, а не рядом с ним", () => {
  for (const [path, text] of Object.entries(files)) {
    const at = text.indexOf("<ForeignTypes ");
    if (at < 0) continue;
    const before = text.slice(0, at);
    const inField = before.lastIndexOf("<label") > before.lastIndexOf("</label>");
    const asHint = before.endsWith("hint={");
    expect(inField || asHint, path).toBe(true);
  }
});

// Агент и сайт о НДС не говорят: тип без НДС туда не идёт, и строка об этом есть (D-354).
test("агент и сайт говорят о типах без НДС", () => {
  const told = Object.entries(files)
    .filter(([, text]) => /<ForeignTypes [^>]*bare=\{/.test(text))
    .map(([path]) => path.split("/").pop());
  expect(told.sort()).toEqual(["Console.tsx", "Site.tsx"]);
});

// В половине экрана телефона «Плановая (без НДС)» показывала «Плановая (без Н»: главное терялось.
test("на телефоне поля заказа стоят по 1 в строке", () => {
  const rule = /@media \(max-width: 599px\) \{\s*\.order-fields \{\s*([^}]*)\}/.exec(css);
  expect(rule?.[1].trim()).toBe("grid-template-columns: minmax(0, 1fr);");
  expect(css.lastIndexOf(".order-fields {")).toBe(
    rule!.index + rule![0].indexOf(".order-fields {"),
  );
});
