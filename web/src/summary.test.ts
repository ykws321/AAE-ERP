import { describe, expect, it } from "vitest";
import { recipientLine, sampleText } from "./summary";
import { t } from "./strings";
import type { SummaryRecipient } from "./types";

const row: SummaryRecipient = {
  id: 1,
  user_id: 2,
  name: "Проба",
  active: true,
  phone: "+77015550101",
  metrics: ["leads"],
  sent_on: null,
  status: "",
  error: "",
};

describe("recipientLine", () => {
  it("names the last summary and its message state", () => {
    expect(recipientLine({ ...row, sent_on: "2026-12-02", status: "delivered" })).toBe(
      "Последняя сводка 02.12.2026: доставлено.",
    );
    expect(recipientLine(row)).toBe(t.summary.never);
  });

  it("puts a refusal before the last summary", () => {
    const sent = { ...row, sent_on: "2026-12-01", status: "read" };
    expect(recipientLine({ ...sent, error: "channel_offline" })).toBe(
      t.summary.fails.channel_offline,
    );
    expect(recipientLine({ ...sent, error: "summary_full" })).toBe(t.errors.summary_full);
    expect(recipientLine({ ...sent, error: "x", active: false })).toBe(t.summary.inactive);
  });
});

describe("sampleText", () => {
  it("показывает только выбранные числа, порядок — как в сообщении", () => {
    const lines = { shipped: "Отгружено: 0 ₸", leads: "Новые лиды: 3", plan: "План: не задан" };
    const sample = { head: "Сводка за 23.12.2026", lines, foot: "Подробно" };
    expect(sampleText(sample, ["plan", "shipped"])).toBe(
      "Сводка за 23.12.2026\nОтгружено: 0 ₸\nПлан: не задан\nПодробно",
    );
  });

  it("обмен с 1С стоит: строка об этом есть, только если выбраны числа из 1С", () => {
    const lines = { shipped: "Отгружено: 0 ₸", leads: "Новые лиды: 3" };
    const sample = { head: "Сводка", lines, foot: "Подробно", behind: "Обмен стоит" };
    const now = { ...sample, from_onec: ["shipped", "paid"] };
    expect(sampleText(now, ["shipped", "leads"])).toBe(
      "Сводка\nОтгружено: 0 ₸\nНовые лиды: 3\nОбмен стоит\nПодробно",
    );
    expect(sampleText(now, ["leads"])).toBe("Сводка\nНовые лиды: 3\nПодробно");
    expect(sampleText({ ...now, behind: "" }, ["shipped"])).toBe(
      "Сводка\nОтгружено: 0 ₸\nПодробно",
    );
  });
});
