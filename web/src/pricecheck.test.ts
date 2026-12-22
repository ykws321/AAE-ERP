import { describe, expect, it } from "vitest";
import { countText, priceText } from "./pricecheck";

const NBSP = "\u00a0";

describe("сверка с прайсом (T16)", () => {
  it("цена строки прайса", () => {
    expect(priceText({ price: "815.00", price_docs: "815.00" })).toBe("815\u00a0₸");
    expect(priceText({ price: "1350.00", price_docs: "1450.00" })).toBe(
      `1${NBSP}350${NBSP}₸ без документов / 1${NBSP}450${NBSP}₸ с документами`,
    );
    expect(priceText({ price: null, price_docs: null })).toBe(
      "нет цены: может, нет в\u00a0наличии",
    );
  });

  it("число плитки", () => {
    expect(countText(66.7)).toBe("66,7");
    expect(countText(null)).toBe("—");
    expect(countText(12)).toBe("12");
  });
});
