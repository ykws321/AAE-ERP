import { describe, expect, it } from "vitest";
import { linesText, quantityText, yearText } from "./history";

describe("продажи 1С клиента", () => {
  it("пишет количество без лишних нулей", () => {
    expect(quantityText("2.000")).toBe("2");
    expect(quantityText("0.500")).toBe("0,5");
    expect(quantityText("10")).toBe("10");
  });

  it("собирает товары в 1 строку, товар без связи называет словами", () => {
    expect(
      linesText([
        { product: "Глазурь", quantity: "2.000", unit: "кг" },
        { product: "", quantity: "1.000", unit: "" },
      ]),
    ).toBe("Глазурь 2 кг, товар\u00a01С 1");
  });

  it("пишет итог года с возвратами", () => {
    expect(yearText({ year: 2026, sales: 12, sum: "-200.00" })).toBe(
      "2026: реализаций 12, сумма -200\u00a0₸",
    );
  });
});
