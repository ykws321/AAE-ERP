import { describe, expect, it } from "vitest";
import { formatMetric, periodOf } from "./reports";

const NBSP = " ";

describe("период отчёта", () => {
  it("считает заготовки от дня сервера", () => {
    expect(periodOf("month", "2026-12-01")).toEqual({ from: "2026-12-01", to: "2026-12-01" });
    expect(periodOf("last_month", "2026-01-15")).toEqual({ from: "2025-12-01", to: "2025-12-31" });
    expect(periodOf("last_month", "2026-03-31")).toEqual({ from: "2026-02-01", to: "2026-02-28" });
    expect(periodOf("days30", "2026-12-01")).toEqual({ from: "2026-11-02", to: "2026-12-01" });
    expect(periodOf("year", "2026-12-01")).toEqual({ from: "2026-01-01", to: "2026-12-01" });
  });
});

describe("число метрики", () => {
  it("пишет деньги, счёт, долю, дни и минуты", () => {
    expect(formatMetric("money", "1700.00")).toBe(`1${NBSP}700${NBSP}₸`);
    expect(formatMetric("count", 12500)).toBe(`12${NBSP}500`);
    expect(formatMetric("percent", "66.7")).toBe(`66,7${NBSP}%`);
    expect(formatMetric("percent", "100.0")).toBe(`100${NBSP}%`);
    expect(formatMetric("days", "3.0")).toBe("3 дн.");
    expect(formatMetric("minutes", "12.5")).toBe("12,5 мин");
  });

  it("пустое значение даёт прочерк", () => {
    expect(formatMetric("money", null)).toBe("—");
    expect(formatMetric("percent", undefined)).toBe("—");
  });
});
