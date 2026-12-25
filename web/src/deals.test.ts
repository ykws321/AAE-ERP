import { describe, expect, it } from "vitest";
import { eventText, filledFunnels, taskText } from "./deals";
import { t } from "./strings";
import type { DealEvent, TaskItem } from "./types";

const base: TaskItem = {
  id: 1,
  claim_id: null,
  deal_id: 1,
  client: "Проба",
  funnel: "return",
  kind: "waiting",
  title: "",
  due_at: "2026-12-02T10:00:00+05:00",
  state: "open",
  overdue: false,
  can_reopen: false,
  assignee: "",
};

describe("воронка без сделок", () => {
  const order = ["new_client", "return", "repeat"];

  it("подсказывает воронки, где сделки есть, в порядке списка", () => {
    expect(filledFunnels("new_client", { repeat: 1, return: 3 }, order)).toEqual([
      { code: "return", total: 3 },
      { code: "repeat", total: 1 },
    ]);
  });

  it("молчит, когда в открытой воронке сделки есть или их нет нигде", () => {
    expect(filledFunnels("return", { new_client: 2, return: 3 }, order)).toEqual([]);
    expect(filledFunnels("new_client", {}, order)).toEqual([]);
  });
});

describe("текст задачи сделки", () => {
  it("берёт подпись задачи этапа из воронки сделки", () => {
    expect(taskText(base)).toBe("Проверить, что клиент сделал заказ");
    expect(taskText({ ...base, funnel: "new_client", kind: "new" })).toBe("Ответить клиенту");
  });

  it("показывает текст человека и код этапа без подписи", () => {
    expect(taskText({ ...base, title: "Позвонить в 15:00" })).toBe("Позвонить в 15:00");
    expect(taskText({ ...base, kind: "unknown" })).toBe("unknown");
  });
});

describe("история сделки (круг 98)", () => {
  const text = (action: string, extra: Partial<DealEvent> = {}) =>
    eventText("new_client", { action: `deals.${action}`, at: "", by: "", data: {}, ...extra });

  it("называет, кому передали сделку", () => {
    const data = { from: 3, to: 5 };
    expect(text("reassigned", { data, whom: "Тимур" })).toBe("Сделка передана: Тимур");
    expect(text("reassigned", { data: { from: 3, to: null }, whom: "" })).toBe(
      `Сделка передана: ${t.deals.toNobody}`,
    );
    // Прежний сервер имени не отдаёт: «без менеджера» было бы выдумкой.
    expect(text("reassigned", { data })).toBe("Сделка передана");
    // Имя стоит только у передачи: у других записей поле пустое.
    expect(text("created", { whom: "" })).toBe("Сделка создана");
  });

  it("называет задачу, этап, причину и договорённость", () => {
    expect(text("task_done", { task: { title: "", kind: "new" } })).toBe(
      "Задача сделана: Ответить клиенту",
    );
    expect(text("task_added", { task: { title: "Позвонить", kind: "" } })).toBe(
      "Задача поставлена: Позвонить",
    );
    expect(text("task_done", { task: null })).toBe("Задача сделана");
    expect(text("stage_changed", { data: { from: "new", to: "qualify" } })).toBe(
      `Новый этап: ${t.dealStages.new_client_qualify}`,
    );
    expect(text("lost", { data: { reason: "price" } })).toBe(`Отказ: ${t.dealReasons.price}`);
    // День давно прошёл, а запись говорит о том дне: «Спросите снова» — не история.
    const data = { outcome: "will_order", on: "2025-01-15" };
    expect(text("outcome", { data })).toBe("Результат сигнала: Заказ будет 15.01.2025");
    expect(text("неизвестное")).toBe("неизвестное");
  });
});
