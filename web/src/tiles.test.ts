import { describe, expect, it } from "vitest";
import { tileColumns } from "./tiles";

describe("сетка плиток", () => {
  it("последняя плитка не стоит в ряду одна", () => {
    for (let count = 3; count <= 24; count += 1) {
      const { mid, wide, full, tail } = tileColumns(count);
      expect(count % wide, `широко, плиток ${count}`).not.toBe(1);
      expect(count % full, `во всю ширину, плиток ${count}`).not.toBe(1);
      expect(count % mid === 1, `средне, плиток ${count}`).toBe(tail);
    }
  });

  it("число плиток в ряду для наших панелей", () => {
    const rows = [3, 4, 5, 6, 7, 8, 10, 12, 13, 14].map((count) => {
      const { mid, wide, full, tail } = tileColumns(count);
      return [count, mid, wide, full, tail];
    });
    expect(rows).toEqual([
      [3, 3, 3, 3, false],
      [4, 4, 4, 4, false],
      [5, 3, 5, 5, false],
      [6, 3, 3, 6, false],
      [7, 4, 4, 4, false],
      [8, 4, 4, 4, false],
      [10, 4, 5, 5, false],
      [12, 4, 4, 6, false],
      [13, 4, 5, 5, true],
      [14, 3, 5, 5, false],
    ]);
  });

  it("1 и 2 плитки не растягиваются на весь ряд", () => {
    expect([1, 2].map((count) => tileColumns(count).wide)).toEqual([4, 4]);
    expect([1, 2].map((count) => tileColumns(count).tail)).toEqual([false, false]);
  });
});
