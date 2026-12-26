import { describe, expect, it } from "vitest";
import { ApiError } from "./api";
import {
  dismissRejected,
  dropOthers,
  flush,
  isNoLink,
  keep,
  othersMarks,
  OUTBOX_KEY,
  pendingFor,
  queue,
  readBox,
  withMarks,
} from "./outbox";
import type { Mark } from "./outbox";

function memory(): Storage {
  const data = new Map<string, string>();
  return {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
    removeItem: (key: string) => void data.delete(key),
    clear: () => data.clear(),
    key: () => null,
    length: 0,
  };
}

const ANN = 5; // кто вошёл
const BOB = 6;
const offline = () => Promise.reject(new ApiError(0, "server_error"));

describe("очередь отметок склада без связи (S64)", () => {
  it("отметка лежит в хранилище и видна после перезагрузки", () => {
    const store = memory();
    queue(store, { order: 7, path: "/packed", body: { packed: true }, label: "Собран" });
    const again = readBox(store);
    expect(pendingFor(again, 7, ANN)).toHaveLength(1);
    expect(pendingFor(again, 8, ANN)).toHaveLength(0);
  });

  it("новое решение по той же строке заменяет прежнее, другие строки остаются", () => {
    const store = memory();
    queue(store, {
      order: 7,
      path: "/missing",
      body: { line_id: 1, missing: true, note: "нет" },
      label: "строка",
    });
    queue(store, {
      order: 7,
      path: "/missing",
      body: { line_id: 2, missing: true },
      label: "строка",
    });
    queue(store, {
      order: 7,
      path: "/missing",
      body: { line_id: 1, missing: false },
      label: "строка",
    });
    const marks = readBox(store).marks;
    expect(marks.map((mark) => [mark.body.line_id, mark.body.missing])).toEqual([
      [2, true],
      [1, false],
    ]);
  });

  it("память браузера полна: отметка не легла, и CRM не говорит «ждёт связи»", () => {
    const mark = { order: 7, path: "/packed", body: { packed: true }, label: "Собран" } as const;
    const full = {
      ...memory(),
      setItem: () => {
        throw new DOMException("full", "QuotaExceededError");
      },
    };
    expect(keep(full, mark)).toBe(false);
    const store = memory();
    expect(keep(store, mark)).toBe(true);
    expect(readBox(store).marks).toHaveLength(1);
  });

  it("испорченное хранилище даёт пустую очередь", () => {
    const store = memory();
    store.setItem(OUTBOX_KEY, "{не json");
    expect(readBox(store)).toEqual({ marks: [], rejected: [] });
    store.setItem(OUTBOX_KEY, JSON.stringify({ marks: [{ id: 1 }, null], rejected: [] }));
    expect(readBox(store).marks).toEqual([]);
  });

  it("нет связи: отправка стоит, отметки ждут", async () => {
    const store = memory();
    queue(store, { order: 7, path: "/packed", body: { packed: true }, label: "Собран" });
    expect(await flush(store, ANN, offline)).toEqual({ sent: 0, left: 1 });
    expect(readBox(store).marks).toHaveLength(1);
  });

  it("связь вернулась: отметки уходят по порядку и очередь пустеет", async () => {
    const store = memory();
    queue(store, {
      order: 7,
      path: "/missing",
      body: { line_id: 3, missing: true },
      label: "строка",
    });
    queue(store, { order: 7, path: "/packed", body: { packed: false }, label: "Собран" });
    const sent: string[] = [];
    const result = await flush(store, ANN, async (mark: Mark) => {
      sent.push(`${mark.order}${mark.path}`);
    });
    expect(result).toEqual({ sent: 2, left: 0 });
    expect(sent).toEqual(["7/missing", "7/packed"]);
    expect(readBox(store).marks).toEqual([]);
  });

  it("повтор принятой отметки «Собран» не ошибка, другой отказ — в список «не принято»", async () => {
    const store = memory();
    queue(store, { order: 7, path: "/packed", body: { packed: true }, label: "Собран" });
    queue(store, { order: 8, path: "/packed", body: { packed: true }, label: "Собран" });
    queue(store, {
      order: 9,
      path: "/missing",
      body: { line_id: 1, missing: true },
      label: "строка",
    });
    const result = await flush(store, ANN, (mark) =>
      Promise.reject(new ApiError(409, mark.order === 7 ? "already_packed" : "missing_lines")),
    );
    expect(result).toEqual({ sent: 1, left: 0 });
    const box = readBox(store);
    expect(box.rejected.map((item) => [item.order, item.label, item.code])).toEqual([
      [8, "Собран", "missing_lines"],
      [9, "строка", "missing_lines"],
    ]);
    expect(dismissRejected(store, ANN).rejected).toEqual([]);
  });

  it("отметка, добавленная во время отправки, тоже уходит", async () => {
    const store = memory();
    queue(store, { order: 7, path: "/packed", body: { packed: true }, label: "Собран" });
    const sent: number[] = [];
    await flush(store, ANN, async (mark) => {
      sent.push(mark.order);
      if (mark.order === 7)
        queue(store, { order: 8, path: "/packed", body: { packed: true }, label: "Собран" });
    });
    expect(sent).toEqual([7, 8]);
  });

  it("2 запуска отправки сразу шлют каждую отметку 1 раз", async () => {
    const store = memory();
    queue(store, { order: 7, path: "/packed", body: { packed: true }, label: "Собран" });
    let calls = 0;
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    const send = async () => {
      calls += 1;
      await gate;
    };
    const first = flush(store, ANN, send);
    const second = flush(store, ANN, send);
    release();
    await Promise.all([first, second]);
    expect(calls).toBe(1);
  });

  it("isNoLink: обрыв связи и прокси без сервера, не ответ сервера", () => {
    expect(isNoLink(new ApiError(0, "server_error"))).toBe(true);
    expect(isNoLink(new ApiError(502, "server_error"))).toBe(true);
    expect(isNoLink(new ApiError(500, "server_error"))).toBe(false);
    expect(isNoLink(new ApiError(409, "bad_stage"))).toBe(false);
    expect(isNoLink(new Error("x"))).toBe(false);
  });

  it("истёк вход или сервер занят: отметки ждут, не теряются", async () => {
    for (const status of [401, 429, 500, 503]) {
      const store = memory();
      queue(store, { order: 7, path: "/packed", body: { packed: true }, label: "Собран" });
      const result = await flush(store, ANN, () => Promise.reject(new ApiError(status, "x")));
      expect(result).toEqual({ sent: 0, left: 1 });
      expect(readBox(store).rejected).toEqual([]);
    }
  });
});

// Общий телефон склада: 1 кладовщик отметил без связи, вошёл другой (T62, круг 62).
describe("очередь 2 сотрудников на 1 устройстве", () => {
  const packed = (order: number, who?: number) => ({
    ...{ order, path: "/packed" as const, body: { packed: true }, label: "Собран", who },
  });
  const orders = (marks: Mark[]) => marks.map((mark) => mark.order);

  it("на сервер уходят только свои отметки и отметки прежней версии CRM", async () => {
    const store = memory();
    queue(store, packed(7, ANN));
    queue(store, packed(8, BOB));
    queue(store, packed(9));
    const sent: number[] = [];
    const result = await flush(store, BOB, async (mark) => void sent.push(mark.order));
    expect(sent).toEqual([8, 9]);
    expect(result).toEqual({ sent: 2, left: 0 });
    expect(orders(readBox(store).marks)).toEqual([7]);
    expect(orders(othersMarks(readBox(store), BOB))).toEqual([7]);
    expect(pendingFor(readBox(store), 7, BOB)).toEqual([]);
    expect(orders(pendingFor(readBox(store), 7, ANN))).toEqual([7]);
  });

  it("своё решение не заменяет чужое по тому же заказу", () => {
    const store = memory();
    queue(store, packed(7, ANN));
    queue(store, { ...packed(7, BOB), body: { packed: false } });
    queue(store, packed(7, BOB));
    expect(readBox(store).marks.map((mark) => mark.who)).toEqual([ANN, BOB]);
  });

  it("отказ видит тот, чья отметка; убрать чужие — свои остаются", async () => {
    const store = memory();
    queue(store, packed(7, ANN));
    queue(store, packed(8, BOB));
    await flush(store, ANN, () => Promise.reject(new ApiError(409, "stage")));
    expect(readBox(store).rejected).toEqual([
      { order: 7, label: "Собран", code: "stage", who: ANN },
    ]);
    expect(dismissRejected(store, BOB).rejected).toHaveLength(1);
    expect(dismissRejected(store, ANN).rejected).toEqual([]);
    queue(store, packed(9, ANN));
    expect(orders(dropOthers(store, BOB).marks)).toEqual([8]);
  });
});

describe("заказ с отметками из очереди (T62)", () => {
  const order = {
    actions: ["missing", "pack", "ship"],
    lines_items: [
      { id: 1, missing: false, missing_note: "" },
      { id: 2, missing: false, missing_note: "" },
    ],
  };
  const torn = {
    actions: ["missing"],
    lines_items: [order.lines_items[0], { id: 2, missing: true, missing_note: "порвана" }],
  };
  const mark = (path: Mark["path"], body: Mark["body"]): Mark => ({
    id: "m",
    order: 7,
    path,
    body,
    label: "",
    at: "",
  });

  it("очередь пуста: заказ прежний", () => {
    expect(withMarks(order, [])).toBe(order);
  });

  it("«Товара нет» и «Товар есть» видны в своей строке, другая строка прежняя", () => {
    const none = withMarks(order, [
      mark("/missing", { line_id: 1, missing: true, note: "нет 2 кг" }),
    ]);
    expect(none.lines_items[0]).toEqual({ id: 1, missing: true, missing_note: "нет 2 кг" });
    expect(none.lines_items[1]).toBe(order.lines_items[1]);
    const back = withMarks(torn, [mark("/missing", { line_id: 2, missing: false })]);
    expect(back.lines_items[1]).toEqual({ id: 2, missing: false, missing_note: "" });
    expect(back.actions).toEqual(torn.actions);
  });

  it("«Собран» ждёт связи: дальше предлагается «Не собран», «Товара нет» снимает сборку", () => {
    const packed = mark("/packed", { packed: true });
    expect(withMarks(order, [packed]).actions).toEqual(["missing", "unpack", "ship"]);
    const lost = mark("/missing", { line_id: 1, missing: true });
    // Дальше ни «Собран», ни «Отгружено»: сервер их не примет, пока товара нет (круг 45).
    expect(withMarks(order, [packed, lost]).actions).toEqual(["missing"]);
    expect(withMarks(order, [lost]).actions).toEqual(["missing"]);
    const found = mark("/missing", { line_id: 1, missing: false });
    expect(withMarks(order, [found]).actions).toEqual(order.actions);
    const undone = mark("/packed", { packed: false });
    expect(withMarks({ ...order, actions: ["unpack"] }, [undone]).actions).toEqual(["pack"]);
  });
});
