import { describe, expect, it } from "vitest";
import { campaignMetric, segmentText } from "./campaigns";

const NBSP = "\u00a0";
const POINTS = `${NBSP}п.${NBSP}п.`;

describe("campaignMetric", () => {
  it("shows the net effect with a sign in percentage points", () => {
    expect(campaignMetric("points", "5.0")).toBe(`+5${POINTS}`);
    expect(campaignMetric("points", "-2.5")).toBe(`−2,5${POINTS}`);
    expect(campaignMetric("points", "0.0")).toBe(`0${POINTS}`);
  });

  it("shows a dash when there is no number", () => {
    expect(campaignMetric("points", null)).toBe("—");
    expect(campaignMetric("percent", null)).toBe("—");
  });

  it("shows shares and money like the reports", () => {
    expect(campaignMetric("percent", "12.5")).toBe(`12,5${NBSP}%`);
    expect(campaignMetric("count", 1250)).toBe(`1${NBSP}250`);
  });
});

describe("segmentText", () => {
  it("adds the city to the region segment only", () => {
    expect(segmentText("city", "Шымкент")).toBe("Регион: Шымкент");
    expect(segmentText("debtors", "")).toBe("Должники");
    expect(segmentText("city", "")).toBe("Регион");
    expect(segmentText("vip", "")).toBe("vip");
  });
});
