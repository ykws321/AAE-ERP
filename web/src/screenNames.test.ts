// Подсказка называет место: «Сообщения» → «Номера». Такое место на экране есть (T62, круг 128).
// «Номера и ящики» стояли в 2 текстах ошибок, а представление называется «Номера».
import { expect, test } from "vitest";
import css from "./sections.css?raw";
import { t } from "./strings";
import source from "./strings.ts?raw";

const plain = source.replace(/^\s*\/\/.*$/gm, "").replaceAll("\\u00a0", " ");
const texts = [...plain.matchAll(/"((?:[^"\\]|\\.)*)"|`((?:[^`\\]|\\.)*)`/g)].map(
  (found) => found[1] ?? found[2] ?? "",
);
const clean = (text: string) =>
  text
    .trim()
    .replace(/[:.…]+$/, "")
    .toLowerCase();
const labels = new Set(texts.filter((text) => text.length < 70).map(clean));
// Меню телефона, Excel и WhatsApp — не наши подписи. Остальное — наша подпись в другом падеже.
const OTHERS = ["поделиться", "на экран „домой“", "домой", "файл", "сведения", "защита книги"];
// Меню приложения Instagram: путь к доступу сообщений (T104).
OTHERS.push("сообщения и ответы на истории", "управление сообщениями", "подключённые инструменты");
OTHERS.push("разрешить доступ к сообщениям");
const CASES: Record<string, string> = { "консоли платформы": "консоль платформы" };

test("каждое место из подсказки с путём есть на экране", () => {
  const paths = texts.filter((text) => /»[^«]{0,3}→[^«]{0,3}«/.test(text));
  expect(paths.length).toBeGreaterThan(12);
  const lost = paths.flatMap((text) =>
    [...text.matchAll(/«([^«»$]{2,60})»/g)]
      .map((found) => clean(found[1]))
      .filter((name) => !OTHERS.includes(name) && !labels.has(CASES[name] ?? name)),
  );
  expect(lost).toEqual([]);
});

// Оплату отмечает сама CRM по 1С (T10) и сотрудник в «Проверке оплат» — не 1 бухгалтерия.
test("подсказка об отметке оплаты не называет 1 бухгалтерию", () => {
  const alone = texts.filter((text) =>
    /(отмечает|ставит) бухгалтерия|бухгалтерия отмечает/i.test(text),
  );
  // Возврат денег в отменённом заказе и правда отмечает только бухгалтерия.
  expect(alone.filter((text) => !text.includes("Деньги вернули"))).toEqual([]);
  expect(texts.filter((text) => text.includes("CRM отметит сама")).length).toBeGreaterThan(2);
});

test("паузу рассылки задаёт номер: «1 сообщение в минуту» экран не обещает", () => {
  expect(texts.filter((text) => /сообщени\S+ в минуту/.test(text))).toEqual([]);
});

test("перед знаком процента стоит неразрывный пробел", () => {
  expect(source.replaceAll("\\u00a0%", "").match(/.*[}\d]%.*/g) ?? []).toEqual([]);
});

test("«смотрите» и «отметку» называют настоящую подпись", () => {
  const named = texts.flatMap((text) =>
    [...text.matchAll(/(?:смотрите|отметку|нажмите|Нажмите) «([^«»$]{2,60})»/g)].map((found) =>
      clean(found[1]),
    ),
  );
  expect(named.length).toBeGreaterThan(10);
  // «Привязка устройства» — кнопка WhatsApp в телефоне.
  expect(named.filter((name) => !labels.has(name) && name !== "привязка устройства")).toEqual([]);
});

test("1С не назвала номер документа — подпись без пустого «№»", () => {
  const { onecSale: sale, onecBill: bill } = t.orders;
  const lines = (number: string) => [
    ...[sale.done, sale.posted, sale.old, sale.left, sale.gone].map((text) =>
      text("Накладная", number),
    ),
    sale.notPosted("Накладная", number, "нет"),
    ...[bill.done, bill.lost, bill.old].map((text) => text(number)),
  ];
  expect(lines("").filter((text) => text.includes("№"))).toEqual([]);
  expect(lines("00000004772").filter((text) => !text.includes("№\u00a04772"))).toEqual([]);
});

test("заметка заказа не липнет к строке о сроке оплаты", () => {
  expect(css).toMatch(/\.late-line \+ \.order-note \{\s*margin-top: 12px;/);
});
