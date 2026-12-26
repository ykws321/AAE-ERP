import { describe, expect, it } from "vitest";
import {
  firstDay,
  gridPeriod,
  monthText,
  newRule,
  parseSteps,
  ruleBody,
  shownRule,
  withKind,
} from "./bonus";
import type { BonusGrid } from "./types";

describe("сетки бонусов (S59)", () => {
  it("новое правило не платит, пока его не заполнят", () => {
    const rule = newRule("percent");
    expect(rule).toMatchObject({ kind: "percent", scope: "own", rate: "0", threshold: "0" });
    expect(newRule("steps").steps).toEqual(["25", "25", "10"]);
    expect(newRule("fixed")).toMatchObject({ event: "new_client", amount: "0" });
  });

  it("смена вида оставляет общие поля и убирает поля прошлого вида", () => {
    const rule = { ...newRule("percent"), name: "Профит", base: "margin_1c" as const, gate: "80" };
    const steps = withKind(rule, "steps");
    expect(steps).toMatchObject({ name: "Профит", base: "margin_1c", gate: "80", unit: "month" });
    expect("rate" in steps).toBe(false);
  });

  it("ступени из поля и тело правила для сервера", () => {
    expect(parseSteps("25/25; 10")).toEqual(["25", "25", "10"]);
    const steps = { ...newRule("steps"), steps: ["25", " 2,5", ""] };
    expect(ruleBody(steps).steps).toEqual(["25", "2.5"]);
    const percent = {
      ...newRule("percent"),
      rate: "0,2",
      threshold: "25 000 000",
      rates: { "7": "1,1" },
      people: [7],
    };
    expect(ruleBody(percent)).toMatchObject({
      rate: "0.2",
      threshold: "25000000",
      rates: { "7": "1.1" },
      people: [],
    });
    expect(ruleBody({ ...newRule("fixed"), amount: "" }).amount).toBe("0");
    // Точка между разрядами: 25 миллионов, а не 25 (T62, круг 110). Процент остаётся дробью.
    expect(ruleBody({ ...percent, threshold: "25.000.000", cap: "500.000" })).toMatchObject({
      threshold: "25000000",
      cap: "500000",
    });
    expect(ruleBody({ ...newRule("fixed"), amount: "5.000" }).amount).toBe("5000");
    const sums = { ...newRule("steps"), value: "amount" as const, steps: ["5.000", "3 000"] };
    expect(ruleBody(sums).steps).toEqual(["5000", "3000"]);
    expect(ruleBody({ ...newRule("steps"), steps: ["2.500"] }).steps).toEqual(["2.500"]);
    expect("rate" in ruleBody(newRule("fixed"))).toBe(false);
  });

  it("числа с сервера в полях — без лишних нулей", () => {
    const rule = {
      ...newRule("steps"),
      steps: ["25.00", "25.00", "10.00"],
      gate: "80.00",
      cap: "0.00",
    };
    expect(shownRule(rule)).toMatchObject({ steps: ["25", "25", "10"], gate: "80", cap: "0" });
    const percent = { ...newRule("percent"), rate: "0.20", rates: { "7": "1.10" } };
    expect(shownRule(percent)).toMatchObject({ rate: "0.2", rates: { "7": "1.1" } });
  });

  it("срок сетки и месяцы", () => {
    const grid: BonusGrid = {
      id: 1,
      name: "Проба",
      status: "archive",
      since: "2026-01-01",
      until: "2026-11-01",
      rules: [],
      updated_by: "",
      updated_at: null,
      activated_by: "",
      activated_at: null,
    };
    expect(gridPeriod(grid)).toBe("Архив:\u00a001.2026–11.2026");
    expect(gridPeriod({ ...grid, status: "active", until: null })).toBe(
      "В\u00a0работе с\u00a001.2026",
    );
    expect(gridPeriod({ ...grid, status: "draft", since: null })).toBe("Черновик");
    expect(monthText("2026-12-01")).toBe("12.2026");
    expect(firstDay("2027-01")).toBe("2027-01-01");
  });
});
