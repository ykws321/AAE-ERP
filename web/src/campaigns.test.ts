import { describe, expect, it } from "vitest";
import {
  campaignMetric,
  fillText,
  nextStep,
  sampleValues,
  segmentText,
  stopNote,
  withCondition,
} from "./campaigns";

const NBSP = "\u00a0";
const POINTS = `${NBSP}п.${NBSP}п.`;

describe("stopNote", () => {
  it("ends with a colon only when a message sample follows", () => {
    expect(stopNote("", "  ")).toBe("Система добавит строку отказа в конец каждого сообщения.");
    expect(stopNote("Здравствуйте", "")).toMatch(/сообщения:$/);
    expect(stopNote("", "Вариант Б")).toMatch(/сообщения:$/);
  });
});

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
  const row = { segment: "", city: "", product: "", group: "", group_without: "" };
  it("adds the city, the product or the groups of the segment", () => {
    expect(segmentText({ ...row, segment: "city", city: "Шымкент" })).toBe("Регион: Шымкент");
    expect(segmentText({ ...row, segment: "debtors" })).toBe("Должники");
    expect(segmentText({ ...row, segment: "city" })).toBe("Регион");
    expect(segmentText({ ...row, segment: "vip" })).toBe("vip");
    expect(segmentText({ ...row, segment: "product", product: "Глазурь" })).toBe(
      "Покупатели товара за 90\u00a0дней: Глазурь",
    );
    expect(segmentText({ ...row, segment: "waitlist" })).toBe("Лист ожидания: товара не было");
    expect(
      segmentText({ ...row, segment: "white_spot", group: "Начинки", group_without: "Глазурь" }),
    ).toBe("Белое пятно: берёт «Начинки», не берёт «Глазурь»");
  });
});

describe("fillText", () => {
  it("puts the order data into the fields and keeps an unknown field", () => {
    expect(fillText("Заказ № {номер} на {сумма}", { номер: "128", сумма: "5 ₸" })).toBe(
      "Заказ № 128 на 5 ₸",
    );
    expect(fillText("Срок {срок}", { номер: "1" })).toBe("Срок {срок}");
  });
});

describe("sampleValues", () => {
  it("gives tomorrow as the due date, also at the end of a month", () => {
    const values = sampleValues(new Date("2026-12-31T23:30+05:00"), {
      product: "Какао 1 кг",
      products: "Какао 1 кг, Глазурь 5 кг",
      prices: "• Какао 1 кг — 5 000 ₸",
    });
    expect(values.срок).toBe("01.01.2027");
    expect(values.сумма).toBe(`120${NBSP}000${NBSP}₸`);
    expect(values.товар).toBe("Какао 1 кг"); // «Снова в наличии» (S43)
    expect(values.товары).toBe("Какао 1 кг, Глазурь 5 кг"); // «Новинка» (S102)
    expect(values.прайс).toBe("• Какао 1 кг — 5 000 ₸"); // «Личный прайс» (S102)
  });
});

describe("chain steps", () => {
  it("puts a new step on the next day, not past day 90", () => {
    expect(nextStep([]).day).toBe(0);
    const step = { day: 3, if: "always", do: "task", to: "owner", text: "Звонок" };
    expect(nextStep([step])).toEqual({ day: 4, if: "always", do: "task", to: "owner", text: "" });
    expect(nextStep([{ ...step, day: 90 }]).day).toBe(90);
  });

  it("drops the else branch when the condition becomes always", () => {
    const step = {
      day: 3,
      if: "no_reply",
      do: "task",
      text: "Позвонить",
      else: { do: "task", text: "Спасибо" },
    };
    expect(withCondition(step, "no_order")).toEqual({ ...step, if: "no_order" });
    const always = withCondition(step, "always");
    expect(always.if).toBe("always");
    expect("else" in always).toBe(false);
  });
});
