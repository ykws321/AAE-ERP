// @vitest-environment jsdom
// Номер клиента — ссылка для звонка (T62, круг 54). В диалоге без карточки, в заявке с сайта и в
// «Поиске компаний» он был текстом: с телефона цифры переписывали руками.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { expect, test } from "vitest";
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
