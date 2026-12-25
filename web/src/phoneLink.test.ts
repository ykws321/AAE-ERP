// @vitest-environment jsdom
// Номер клиента — ссылка для звонка (T62, круг 54). В диалоге без карточки, в заявке с сайта и в
// «Поиске компаний» он был текстом: с телефона цифры переписывали руками.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { expect, test } from "vitest";
import css from "./sections.css?raw";
import PhoneLink from "./sections/PhoneLink";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const show = async (phone: string) => {
  const box = document.createElement("div");
  await act(async () => createRoot(box).render(createElement(PhoneLink, { phone })));
  return box;
};

test.each([
  ["+77000000001", "+7 700 000 00 01"],
  ["+996555000001", "+996555000001"],
])("по номеру %s звонят", async (phone, text) => {
  const link = (await show(phone)).querySelector("a");
  expect([link?.getAttribute("href"), link?.textContent]).toEqual([`tel:${phone}`, text]);
});

test.each(["77000000001", "123", "a@example.kz", "+7700", "+7700000000100000"])(
  "«%s» — не номер: остаётся текстом",
  async (text) => {
    const box = await show(text);
    expect([box.querySelector("a"), box.textContent]).toEqual([null, text]);
  },
);

// Номер и почту копируют в WhatsApp и в 1С: мышь выделяет их, а не тянет ссылку (T62, круг 113).
test.each([
  ["выделили и отпустили на номере", { from: 10, to: 90, detail: 1 }, true],
  ["нажали, рука дрогнула", { from: 10, to: 13, detail: 1 }, false],
  ["открыли с клавиатуры", { from: 90, to: 0, detail: 0 }, false],
])("номер: %s", async (_, { from, to, detail }, stopped) => {
  const link = (await show("+77000000001")).querySelector("a")!;
  expect(link.getAttribute("draggable")).toBe("false");
  document.body.append(link.parentElement!);
  const send = (kind: string, clientX: number) => {
    const event = new MouseEvent(kind, { bubbles: true, cancelable: true, clientX, detail });
    link.dispatchEvent(event);
    return event.defaultPrevented;
  };
  send("mousedown", from);
  expect(send("click", to)).toBe(stopped);
});

test("выделение начинается и на самой ссылке", () => {
  expect(css).toMatch(/\na\.link\[draggable="false"\] \{\n {2}user-select: text;\n\}/);
});

// Ссылка наружу в тексте — только OutLink: своя ссылка не дала бы выделить и скопировать текст.
test("звонок, почту и сайт открывает 1 компонент", () => {
  const files = import.meta.glob<string>("./sections/*.tsx", {
    query: "?raw",
    import: "default",
    eager: true,
  });
  expect(Object.keys(files).length).toBeGreaterThan(40);
  const own = Object.entries(files).filter(([, code]) => /href=[^\n]*(?:tel:|mailto:)/.test(code));
  expect(own.map(([path]) => path)).toEqual(["./sections/PhoneLink.tsx"]);
});

// Номер человека на экране выводит 1 компонент. Список ниже — места, где номер стоит внутри
// кнопки, флажка или строки-ссылки, и номера самой компании: там звонок не нужен.
test("номер клиента не стоит простым текстом", () => {
  const files = import.meta.glob<string>("./sections/*.tsx", {
    query: "?raw",
    import: "default",
    eager: true,
  });
  const plain = Object.entries(files)
    .filter(([, code]) => code.includes("formatPhone("))
    .map(([path]) => path.replace("./sections/", ""));
  expect(Object.keys(files).length).toBeGreaterThan(40);
  expect(plain.sort()).toEqual([
    "Clients.tsx",
    "ContactWindow.tsx",
    "ImportWizard.tsx",
    "Numbers.tsx",
    "Pairs.tsx",
    "PhoneLink.tsx",
    "RecipientField.tsx",
    "SummaryBlock.tsx",
  ]);
});
