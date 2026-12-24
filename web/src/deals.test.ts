import { describe, expect, it } from "vitest";
import { filledFunnels, taskText } from "./deals";
import type { TaskItem } from "./types";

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
