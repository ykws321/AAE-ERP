import { describe, expect, it } from "vitest";
import { dialogLabel, labelClass, labelTitle } from "./labels";

describe("метки номеров (S68)", () => {
  it("1–4 — свой цвет, 0 и всё другое — «Другие»", () => {
    expect([1, 2, 3, 4].map(labelClass)).toEqual(["cat-1", "cat-2", "cat-3", "cat-4"]);
    expect([0, 5, -1, 2.5].map(labelClass)).toEqual([
      "cat-other",
      "cat-other",
      "cat-other",
      "cat-other",
    ]);
    expect(labelTitle(2, "Общий")).toBe("Общий");
    expect(labelTitle(0, "Пятый")).toBe("Другие номера");
  });

  it("цвет диалога берётся у номера, а не у места номера в списке", () => {
    // Менеджер видит 2 номера из 4: «Общий» у него 2-й, но метка 3.
    const mine = [
      { id: 11, label: 1 },
      { id: 13, label: 3 },
    ];
    expect(dialogLabel(mine, 13)).toBe(3);
    expect(dialogLabel(mine.slice(1), 13)).toBe(3);
    expect(dialogLabel(mine, 99)).toBe(0);
  });
});
