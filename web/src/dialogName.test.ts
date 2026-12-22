import { expect, test } from "vitest";
import { cardName, dialogFacts, dialogName, nameText } from "./dialogName";

const base = { title: "", phone: "", address: "", channel: "Продажи 1", client: "" };

test("номер вместо имени стоит 1 раз", () => {
  const dialog = {
    ...base,
    title: "+7 700 111 22 33",
    phone: "+77001112233",
    client: "+77001112233",
  };
  expect(dialogName(dialog)).toBe("+7 700 111 22 33");
  expect(dialogFacts(dialog, [dialog.client, dialog.channel])).toEqual(["Продажи 1"]);
});

test("номер без пробелов в имени показан с пробелами", () => {
  expect(dialogName({ ...base, title: "77001112233" })).toBe("+7 700 111 22 33");
});

test("имя клиента-номер читается, название с числом остаётся как есть", () => {
  expect(nameText("+77010000002")).toBe("+7 701 000 00 02");
  expect(nameText("Склад 24")).toBe("Склад 24");
  expect(nameText("ТОО 2020")).toBe("ТОО 2020");
});

test("короткое название в кавычках не рвётся, длинное переносится", () => {
  expect(nameText("Кондитерская «Сладкий дом»")).toBe("Кондитерская «Сладкий\u00a0дом»");
  expect(nameText('ТОО "Нан үйі"')).toBe('ТОО "Нан\u00a0үйі"');
  expect(nameText("Цех «Сладкая жизнь на Абая»")).toBe("Цех «Сладкая жизнь на Абая»");
  expect(nameText("Пекарня Хлебный двор")).toBe("Пекарня Хлебный двор");
});

test("имя, номер и клиент разные: видны все", () => {
  const dialog = { ...base, title: "Дана", phone: "+77001112233", client: "ТОО «Пекарня»" };
  expect(dialogFacts(dialog, [dialog.client, dialog.channel])).toEqual([
    "+7 700 111 22 33",
    "ТОО «Пекарня»",
    "Продажи 1",
  ]);
});

test("клиент назван как собеседник: имя не повторяется", () => {
  const dialog = { ...base, title: "ИП Дана", phone: "+77001112233", client: "ип  дана" };
  expect(dialogFacts(dialog, [dialog.client])).toEqual(["+7 700 111 22 33"]);
});

test("карточка клиента без имени называется как собеседник, с именем — своим именем", () => {
  expect(cardName("+77010000003", "Дана")).toBe("Дана");
  expect(cardName("+77010000003")).toBe("+7 701 000 00 03");
  expect(cardName("ТОО «Пекарня»", "Дана")).toBe("ТОО «Пекарня»");
});

test("название с цифрами — не номер", () => {
  const dialog = { ...base, title: "ТОО 2020 Склад 24", phone: "+77001112233" };
  expect(dialogName(dialog)).toBe("ТОО 2020 Склад 24");
});

test("имя из точек или значка заменяет номер", () => {
  expect(dialogName({ ...base, title: "...", phone: "+77001112233" })).toBe("+7 700 111 22 33");
  expect(dialogName({ ...base, title: "🌸", address: "a@b.kz" })).toBe("a@b.kz");
  expect(dialogName({ ...base, title: "🌸" })).toBe("🌸");
});

test("нет имени и номера: почта, потом канал", () => {
  expect(dialogName({ ...base, address: "a@b.kz" })).toBe("a@b.kz");
  expect(dialogName(base)).toBe("Продажи 1");
  expect(dialogFacts(base, ["Продажи 1", ""])).toEqual([]);
});
