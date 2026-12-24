import { describe, expect, it } from "vitest";
import { freeText, stockColumns, stockNote } from "./products";

describe("остаток в разделе «Товары» (S04)", () => {
  it("колонки: 2 базы — «На складе», 1 база — «Без документов»; среза нет — колонок нет", () => {
    const ready = { stock_state: "ready" as const, stock_at: null };
    expect(stockColumns({ ...ready, two_bases: true })).toEqual([
      "На складе",
      "С\u00a0документами",
    ]);
    expect(stockColumns({ ...ready, two_bases: false })).toEqual([
      "Без документов",
      "С\u00a0документами",
    ]);
    expect(stockColumns({ stock_state: "none", two_bases: true, stock_at: null })).toEqual([]);
    expect(stockColumns({ stock_state: "no_modes", two_bases: false, stock_at: null })).toEqual([]);
  });

  it("число: резерв больше остатка — 0, разряды через пробел, нет числа — прочерк", () => {
    expect(freeText("-3.000", "кг")).toBe("0\u00a0кг");
    expect(freeText("1250.500", "кг")).toBe("1\u00a0250,5\u00a0кг");
    expect(freeText("42.000", "")).toBe("42");
    expect(freeText(null, "кг")).toBe("—");
  });

  it("строка под поиском говорит, почему остатка нет", () => {
    expect(stockNote({ stock_state: "none", two_bases: false, stock_at: null })).toMatch(
      /коннектор их не присылал/,
    );
    expect(stockNote({ stock_state: "no_modes", two_bases: false, stock_at: null })).toMatch(
      /режим документов/,
    );
    expect(
      stockNote({ stock_state: "ready", two_bases: true, stock_at: "2026-12-18T06:00:00Z" }),
    ).toMatch(/^Свободный остаток 1С на /);
    expect(stockNote({ stock_state: "ready", two_bases: true, stock_at: null })).toBeNull();
    // Роль без заказов и склада: ни колонок, ни строки об остатках.
    const hidden = { stock_state: "hidden" as const, two_bases: false, stock_at: null };
    expect(stockNote(hidden)).toBeNull();
    expect(stockColumns(hidden)).toEqual([]);
  });
});
