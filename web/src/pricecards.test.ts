import { describe, expect, it } from "vitest";
import {
  addLine,
  cardBody,
  cardDraft,
  cardFigures,
  emptyDraft,
  perItem,
  smallQty,
} from "./pricecards";
import type { PriceCard } from "./types";

const card: PriceCard = {
  id: 7,
  name: "Проба торт",
  industry_id: null,
  industry: "",
  sale_price: "1500.00",
  units_per_day: "10.00",
  other_share: "20.00",
  extra_cost: "0.00",
  price_type_id: 3,
  price_type: "Опт",
  updated_at: "2026-12-02T10:00:00+05:00",
  lines: [
    {
      product_id: 5,
      name: "Проба глазурь",
      unit: "кг",
      qty: "0.500",
      price: "900.00",
      cost: "450.00",
      month_qty: "152.000",
      month_sum: "136800.00",
    },
  ],
  missing: 0,
  unit_cost: "450.00",
  unit_other: "300.00",
  unit_margin: "750.00",
  margin_share: "50.0",
  month_units: "304.000",
  month_revenue: "456000.00",
  month_profit: "228000.00",
  month_ours: "136800.00",
  clients: 0,
  segment_month: "0.00",
};

describe("техкарта клиента", () => {
  it("переносит техкарту в поля окна и обратно", () => {
    const draft = cardDraft(card);
    expect(draft.sale_price).toBe("1500");
    expect(draft.lines).toEqual([{ product_id: 5, name: "Проба глазурь", unit: "кг", qty: "0,5" }]);
    expect(cardBody({ ...draft, name: "  Торт ", sale_price: "1 500,5", extra_cost: "" })).toEqual({
      name: "Торт",
      industry_id: null,
      sale_price: "1500.5",
      units_per_day: "10",
      other_share: "20",
      batch: 1,
      extra_cost: "0",
      price_type_id: 3,
      lines: [{ product_id: 5, qty: "0.5", unit: "кг" }],
    });
  });

  it("точка между разрядами суммы: «12.500» — 12 500 ₸, а не 12,5 (круг 110)", () => {
    const body = cardBody({ ...cardDraft(card), sale_price: "12.500", extra_cost: "1.250" });
    expect(body).toMatchObject({ sale_price: "12500", extra_cost: "1250" });
    expect(cardBody({ ...cardDraft(card), units_per_day: "1.500" }).units_per_day).toBe("1.500");
  });

  it("единица 1С сменилась: поле пустое, рядом прежнее число (круг 86)", () => {
    const moved = {
      ...card,
      lines: [{ ...card.lines[0], qty: "0.020", unit: "шт", unit_now: "кг" }],
    };
    const [line] = cardDraft(moved).lines;
    expect([line.unit, line.qty, line.was]).toEqual(["кг", "", "0,02\u00a0шт"]);
  });

  it("добавляет товар 1 раз", () => {
    const product = { id: 9, code: "P-9", name: "Проба мука", group: "", measure: "кг" };
    const once = addLine(emptyDraft(), product);
    expect(once.lines).toEqual([{ product_id: 9, name: "Проба мука", unit: "кг", qty: "" }]);
    expect(addLine(once, product)).toBe(once);
  });

  it("показывает ёмкость сегмента только у техкарты с индустрией", () => {
    expect(cardFigures(card).map((figure) => figure.key)).not.toContain("segment_month");
    const keys = cardFigures({ ...card, industry_id: 2, clients: 3 }).map((figure) => figure.key);
    expect(keys).toContain("segment_month");
    expect(cardFigures(card)[2]).toEqual({ key: "margin_share", kind: "percent", value: "50.0" });
  });
});

describe("рецепт на несколько изделий (T62, круг 116)", () => {
  const nb = (text: string) => text.replaceAll(" ", "\u00a0");
  it("малый расход пишет граммами и миллилитрами", () => {
    expect(smallQty("0.001400", "кг")).toBe(nb("1,4 г"));
    expect(smallQty("0.35", "кг.")).toBe(nb("350 г"));
    expect(smallQty("0.000001", "кг")).toBe(nb("0,001 г"));
    expect(smallQty("0.0205", "л")).toBe(nb("20,5 мл"));
    expect(smallQty("1.000000", "кг")).toBe(nb("1 кг"));
    expect(smallQty("0.500000", "шт")).toBe(nb("0,5 шт"));
    expect(smallQty("0", "кг")).toBe(nb("0 кг"));
  });

  it("говорит, сколько выходит на 1 изделие, и молчит, когда это то же число", () => {
    const line = (qty: string, unit = "кг") => ({ product_id: 1, name: "", unit, qty });
    expect(perItem(line("0,14"), "100")).toBe(nb("1,4 г"));
    expect(perItem(line("0,012"), "1")).toBe(nb("12 г"));
    expect(perItem(line("250"), "100")).toBe(nb("2,5 кг"));
    expect(perItem(line("12"), "1")).toBe("");
    expect(perItem(line("3", "шт"), "1")).toBe("");
    for (const [qty, batch] of [
      ["", "10"],
      ["мак", "10"],
      ["5", ""],
      ["5", "0"],
      ["0", "10"],
      ["-5", "10"],
    ])
      expect(perItem(line(qty), batch)).toBe("");
  });

  it("размер рецепта уходит на сервер и возвращается в поле", () => {
    const saved = { ...card, batch: 40, lines: [{ ...card.lines[0], qty: "20" }] };
    const draft = cardDraft(saved);
    expect([draft.batch, draft.lines[0].qty]).toEqual(["40", "20"]);
    expect(cardBody(draft).batch).toBe(40);
    expect(cardDraft(card).batch).toBe("1");
    expect(emptyDraft().batch).toBe("1");
  });
});
