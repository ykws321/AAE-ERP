import { describe, expect, it } from "vitest";
import { taskText } from "./deals";
import type { TaskItem } from "./types";

const base: TaskItem = {
  id: 1,
  deal_id: 1,
  client: "Проба",
  funnel: "return",
  kind: "waiting",
  title: "",
  due_at: "2026-12-02T10:00:00+05:00",
  state: "open",
  overdue: false,
  assignee: "",
};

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
