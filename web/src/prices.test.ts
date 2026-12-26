import { describe, expect, it } from "vitest";
import { fileName } from "./api";
import {
  addProduct,
  discountValue,
  droppedText,
  emptySpec,
  foreignText,
  inTenge,
  priceText,
  pricesHint,
  reasonText,
  removeProduct,
  sections,
  specFrom,
  stateBadge,
  toggleColumn,
  toggleType,
} from "./prices";
import { t } from "./strings";
import type { PriceRow, PriceSetup } from "./types";

const NBSP = " ";
const setup = {
  price_types: [
    { id: 7, name: "Розница", currency: "KZT" },
    { id: 8, name: "Опт", currency: "KZT" },
  ],
  industries: [{ id: 3, name: "Кондитерское производство", count: 1 }],
  groups: [{ name: "Глазури", count: 1 }],
} as PriceSetup;

function row(extra: Partial<PriceRow>): PriceRow {
  return {
    id: 1,
    code: "P-1",
    name: "Глазурь",
    article: "",
    unit: "кг",
    pack: "5 кг",
    group: "Глазури",
    prices: ["1000.00"],
    period: "2026-11-28",
    why: "rubric",
    industries: ["Кондитерское производство"],
    ...extra,
  };
}

describe("состав прайса", () => {
  it("берёт первый тип цен 1С и закрывает пропуски шаблона", () => {
    expect(emptySpec(setup).price_types).toEqual([7]);
    expect(emptySpec(null).price_types).toEqual([]);
    const spec = specFrom({ industries: [3], discount: "5.00" }, setup);
    expect([spec.industries, spec.discount, spec.columns]).toEqual([[3], "5.00", ["pack", "unit"]]);
  });

  it("держит от 1 до 3 типов цен", () => {
    expect(toggleType([7], 7)).toEqual([7]); // последний тип не снимается
    expect(toggleType([7, 8], 7)).toEqual([8]);
    expect(toggleType([1, 2, 3], 4)).toEqual([1, 2, 3]);
    expect(toggleType([1, 2], 3)).toEqual([1, 2, 3]);
  });

  it("ставит колонки в порядке файла", () => {
    expect(toggleColumn(["unit"], "code")).toEqual(["code", "unit"]);
    expect(toggleColumn(["code", "unit"], "code")).toEqual(["unit"]);
  });

  it("переносит товар между «добавлен» и «убран»", () => {
    const spec = emptySpec(setup);
    const added = addProduct({ ...spec, removed: [5] }, 5);
    expect([added.added, added.removed]).toEqual([[5], []]);
    const removed = removeProduct(added, 5);
    expect([removed.added, removed.removed]).toEqual([[], [5]]);
    expect(removeProduct(removed, 5).removed).toEqual([5]);
  });

  it("читает скидку с запятой", () => {
    expect(discountValue(" 7,5 ")).toBe("7.5");
    expect(discountValue("")).toBe("0");
  });
});

describe("строки прайса", () => {
  it("пишет цену с тенге и «по запросу» без цены", () => {
    expect(priceText("12500.00", setup.price_types[0])).toBe(`12${NBSP}500${NBSP}₸`);
    // Тип цен не в тенге: техкарта его не берёт, экран говорит почему (D-353).
    const kinds = ["KZT", "", "USD", "UZS"].map((currency, id) => ({
      id,
      name: `Т${id}`,
      currency,
    }));
    expect(kinds.filter(inTenge).map((kind) => kind.id)).toEqual([0, 1]);
    expect(foreignText(kinds.slice(2))).toBe(
      "Нет в списке: «Т2» ($), «Т3» (UZS). CRM считает в тенге.",
    );
    expect([foreignText([]), foreignText(undefined)]).toEqual(["", ""]);
    expect(priceText("99.50", { id: 1, name: "USD", currency: "USD" })).toBe(`99,50${NBSP}$`);
    expect(priceText("10.00", { id: 1, name: "Без валюты", currency: "" })).toBe("10");
    expect(priceText(null, setup.price_types[0])).toBe("по запросу");
  });

  it("объясняет, почему товар в прайсе", () => {
    expect(reasonText(row({}))).toBe("рубрика: Кондитерское производство");
    expect(reasonText(row({ why: "added", industries: ["Пекарни"] }))).toBe("добавлен вручную");
    expect(reasonText(row({ why: "all", industries: [] }))).toBe("весь каталог");
  });

  it("делит строки по рубрикам", () => {
    const rows = [row({ id: 1 }), row({ id: 2 }), row({ id: 3, group: "" })];
    expect(sections(rows, "group").map((part) => [part.name, part.rows.length])).toEqual([
      ["Глазури", 2],
      ["Без рубрики", 1],
    ]);
    expect(sections(rows, "name")).toEqual([{ name: "", rows }]);
  });

  it("«Отправьте» видит только тот, у кого есть кнопка отправки", () => {
    expect(pricesHint({ can_send: true })).toContain("Отправьте его клиенту");
    expect(pricesHint({ can_send: false })).not.toContain("Отправьте");
    expect(pricesHint({ can_send: false })).toContain("прайс отправляют менеджер");
    expect(pricesHint(null)).toBeUndefined();
  });

  it("красит состояние отправки", () => {
    expect(stateBadge("read")).toBe("state-working");
    expect(stateBadge("failed")).toBe("state-failed");
    expect(stateBadge("queued")).toBe("");
  });
});

describe("имя файла из ответа сервера", () => {
  it("читает имя в UTF-8 и простое имя", () => {
    const name = encodeURIComponent("Прайс для пекарен 01.12.2026.pdf");
    expect(fileName(`attachment; filename*=utf-8''${name}`)).toBe(
      "Прайс для пекарен 01.12.2026.pdf",
    );
    expect(fileName('attachment; filename="price.xlsx"')).toBe("price.xlsx");
    expect(fileName("attachment; filename*=utf-8''%E0%A4%A")).toBe("file");
    expect(fileName("")).toBe("file");
  });
});

describe("шаблон помнит то, чего больше нет", () => {
  const known = {
    industries: [{ id: 3 }, { id: 4 }],
    price_types: [{ id: 1 }, { id: 2 }],
    groups: [{ name: "Глазури" }, { name: "Начинки" }],
  } as unknown as PriceSetup;

  it("убирает части без кнопки на экране: с ними сервер не открывал шаблон", () => {
    const spec = specFrom(
      { industries: [9, 3], price_types: [8, 2], groups: ["Старая", "Начинки"] },
      known,
    );
    expect(spec.industries).toEqual([3]);
    expect(spec.price_types).toEqual([2]);
    expect(spec.groups).toEqual(["Начинки"]);
  });

  it("все типы цены ушли: берёт первый тип, без типа прайс не собрать", () => {
    expect(specFrom({ price_types: [8, 9] }, known).price_types).toEqual([1]);
  });

  it("называет, сколько частей убрано, и молчит, когда всё на месте", () => {
    const text = droppedText(
      { industries: [9, 3], price_types: [8, 7, 2], groups: ["Старая"] },
      known,
    );
    expect(text).toBe(t.priceDropped(1, 2, 1, 0));
    expect(droppedText({ industries: [3], price_types: [2], groups: ["Начинки"] }, known)).toBe("");
    expect(droppedText({ industries: [9] }, known)).toBe(t.priceDropped(1, 0, 0, 0));
    expect(droppedText({ price_types: [9] }, known)).toBe(t.priceDropped(0, 1, 0, 0));
    expect(droppedText({ groups: ["Старая"] }, known)).toBe(t.priceDropped(0, 0, 1, 0));
    expect(droppedText({}, known)).toBe("");
    expect(droppedText({ added: [5, 6] }, known, [6])).toBe(t.priceDropped(0, 0, 0, 1));
    expect(specFrom({ added: [5, 6] }, known, [6]).added).toEqual([5]);
  });
});
