import { expect, test } from "vitest";
import sectionsCss from "./sections.css?raw";
import clients from "./sections/Clients.tsx?raw";
import appCss from "./App.css?raw";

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

/** Правила узкого экрана 320 px. */
const narrow = (css: string) =>
  css
    .split("@media (max-width: 340px) {")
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
