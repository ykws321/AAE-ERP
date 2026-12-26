import { describe, expect, it } from "vitest";
import { linesText, yearText } from "./history";

describe("продажи 1С клиента", () => {
  it("собирает товары в 1 строку, товар без связи называет словами", () => {
    expect(
      linesText([
        { product: "Глазурь", quantity: "1500.500", unit: "кг" },
        { product: "", quantity: "1.000", unit: "" },
      ]),
    ).toBe("Глазурь 1\u00a0500,5\u00a0кг, товар\u00a01С 1");
  });

  it("пишет итог года с возвратами", () => {
    // Сумма года меньше суммы реализаций: строка говорит почему.
    expect(yearText({ year: 2026, sales: 12, returns: 2, sum: "-200.00" })).toBe(
      "2026: реализаций\u00a012, возвратов\u00a02, сумма −200\u00a0₸",
    );
    expect(yearText({ year: 2025, sales: 3, returns: 0, sum: "900.00" })).toBe(
      "2025: реализаций\u00a03, сумма 900\u00a0₸",
    );
  });
});
