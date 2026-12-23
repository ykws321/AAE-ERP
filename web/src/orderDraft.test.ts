// Черновик заказа сохраняется сам (T62, круг 63). Правка во время сохранения не теряется, запись
// идёт по очереди, а чужая правка из другого окна не стирается (D-236).
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import type { Me } from "./api";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Sent = {
  path: string;
  body: { lines?: { quantity: string }[]; note?: string };
  seen?: string;
};
const sent: Sent[] = [];
let answers: { done: (value: unknown) => void; fail: (problem: unknown) => void }[] = [];
let reads = 0;
let server = { quantity: "2.000", note: "", version: "v1", stage: "draft" };
const line = {
  product_id: 9,
  code: "1",
  name: "Глазурь",
  unit: "кг",
  pack_base: null,
  packs: null,
};
// Вторая строка заказа: нужна только там, где важно место строки.
let twin = false;
let frequent: object[] = [];
const salt = {
  ...{ ...line, id: 2, product_id: 10, name: "Соль", position: 2, quantity: "1.000", price: "5" },
  ...{ list_price: "5", manual: false, amount: "5", missing: false, missing_note: "" },
  ...{ stock: null, free: null },
};
const order = () => ({
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: server.stage, docs: "with", checks: [] },
  ...{ deferral_days: 0, files: [], history: [], total: "20.00", price_type_id: null },
  ...{ note: server.note, updated_at: server.version },
  actions: server.stage === "draft" ? ["edit", "submit", "cancel"] : ["repeat"],
  lines_items: [
    {
      ...{ ...line, id: 1, position: 1, quantity: server.quantity, price: "10", list_price: "10" },
      ...{ manual: false, amount: "20", missing: false, missing_note: "", stock: null, free: null },
    },
    ...(twin ? [salt] : []),
  ],
});
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/orders/7")) reads += 1;
    if (path.endsWith("/orders/7")) return Promise.resolve(order());
    if (path.includes("/orders/clients/")) return Promise.resolve({ frequent });
    if (path.includes("/orders/products")) return Promise.resolve([{ ...line, id: 9 }]);
    if (path.endsWith("/setup")) return Promise.resolve({ price_types: [], reasons: [] });
    return Promise.resolve([]);
  },
  postJson: (path: string, body: Sent["body"], seen?: string) => {
    if (path.includes("/demand/")) return Promise.resolve([]);
    sent.push({ path, body, seen });
    return new Promise((done, fail) => answers.push({ done, fail }));
  },
}));

let root: Root;
beforeEach(() => {
  vi.useFakeTimers();
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
});
afterEach(async () => {
  await act(async () => root.unmount());
  vi.useRealTimers();
  document.body.innerHTML = "";
  sent.length = 0;
  answers = [];
  twin = false;
  frequent = [];
  reads = 0;
  server = { quantity: "2.000", note: "", version: "v1", stage: "draft" };
});

const wait = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
const amount = () => document.querySelector<HTMLInputElement>(".order-line input")!;
const quantities = () => sent.map((row) => row.body.lines?.[0]?.quantity);
const button = (name: string) =>
  [...document.querySelectorAll("button")].find((item) => item.textContent === name)!;

async function open() {
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const me = { id: 5, menu: ["orders"], actions: ["orders.work"], role: "manager" };
  const parts = { me: me as unknown as Me, orderId: 7, onClose: () => {} };
  await act(async () => root.render(createElement(OrderWindow, parts)));
  await wait(0);
}

function type(value: string) {
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  return act(async () => {
    set.call(amount(), value);
    amount().dispatchEvent(new Event("input", { bubbles: true }));
  });
}

// Сервер принял запись: отдаёт заказ с новым временем правки.
function accept(at: number, version: string) {
  server = { ...server, quantity: sent[at].body.lines![0].quantity, version };
  return act(async () => answers[at].done(order()));
}

test("правка во время сохранения тоже записана, «Сохранено» её не прячет", async () => {
  await open();
  await type("3");
  await wait(600);
  expect(quantities()).toEqual(["3"]);
  await type("35");
  await accept(0, "v2");
  expect(document.body.textContent).not.toContain(t.orders.saved);
  await wait(600);
  expect(quantities()).toEqual(["3", "35"]);
  await accept(1, "v3");
  expect(document.body.textContent).toContain(t.orders.saved);
  expect(sent.map((row) => row.seen)).toEqual(["v1", "v2"]);
});

test("медленная связь: вторая запись ждёт первую, поэтому порядок не путается", async () => {
  await open();
  await type("3");
  await wait(600);
  await type("35");
  await wait(600);
  await type("350");
  await wait(600);
  expect(quantities()).toEqual(["3"]); // ответа на первую ещё нет
  await accept(0, "v2");
  expect(quantities()).toEqual(["3", "350"]); // промежуточная правка лишняя
  expect(sent[1].seen).toBe("v2");
  await accept(1, "v3");
  expect(document.body.textContent).toContain(t.orders.saved);
});

test("«Отправить заказ» сразу после ввода ждёт запись и называет её версию", async () => {
  await open();
  await type("4");
  await act(async () => button(t.orders.actions.submit).click());
  expect(sent.map((row) => row.path.replace(/.*orders/, ""))).toEqual(["/7"]);
  await accept(0, "v2");
  expect(sent.map((row) => row.path.replace(/.*orders/, ""))).toEqual(["/7", "/7/submit"]);
  expect(sent[1].seen).toBe("v2");
});

test("заказ изменили в другом окне: видно свежий состав и причину, чужое не стёрто", async () => {
  await open();
  await type("3");
  await wait(600);
  server = { ...server, quantity: "50.000", version: "v9" };
  await act(async () => answers[0].fail(new ApiError(409, "changed_elsewhere")));
  await wait(0);
  expect(amount().value).toBe("50");
  expect(document.body.textContent).toContain(t.orders.changedElsewhere);
  await wait(5000);
  expect(sent).toHaveLength(1); // своя правка поверх чужой сама не ушла
  await type("51");
  await wait(600);
  expect(sent[1].seen).toBe("v9");
  await accept(1, "v10");
  expect(document.body.textContent).not.toContain(t.orders.changedElsewhere);
});

test("вторая правка в очереди после чужой замены не уходит", async () => {
  await open();
  await type("3");
  await wait(600);
  await type("35");
  await wait(600);
  server = { ...server, quantity: "50.000", version: "v9" };
  await act(async () => answers[0].fail(new ApiError(409, "changed_elsewhere")));
  await wait(6000);
  expect(quantities()).toEqual(["3"]);
  expect(amount().value).toBe("50");
});

test("ответ потерялся, а запись дошла: это своя правка, набор продолжается", async () => {
  await open();
  await type("3");
  await wait(600);
  server = { ...server, quantity: "3.000", version: "v2" };
  await act(async () => answers[0].fail(new ApiError(0, "server_error")));
  await type("36");
  await wait(600);
  expect(sent[1].seen).toBe("v1");
  await act(async () => answers[1].fail(new ApiError(409, "changed_elsewhere")));
  await wait(0);
  expect(amount().value).toBe("36");
  expect(quantities()).toEqual(["3", "36", "36"]);
  expect(sent[2].seen).toBe("v2");
  await accept(2, "v3");
  expect(document.body.textContent).not.toContain(t.orders.changedElsewhere);
  expect(document.body.textContent).toContain(t.orders.saved);
});

test("отказ не повторяется каждые полсекунды: следующая попытка — через 5 секунд", async () => {
  await open();
  await type("3");
  await wait(600);
  await act(async () => answers[0].fail(new ApiError(0, "server_error")));
  await wait(4000);
  expect(sent).toHaveLength(1);
  await wait(1100);
  expect(sent).toHaveLength(2);
  await act(async () => answers[1].fail(new ApiError(0, "server_error")));
  await type("4"); // правка человека не ждёт
  await wait(600);
  expect(sent).toHaveLength(3);
  expect(reads).toBe(1);
});

test("отказ по существу ждёт правки человека, а не повторяется сам", async () => {
  await open();
  await type("3");
  await wait(600);
  await act(async () => answers[0].fail(new ApiError(400, "bad_quantity")));
  await wait(60000);
  expect(sent).toHaveLength(1);
  expect(document.body.textContent).toContain(t.errors.bad_quantity);
  await type("4");
  await wait(600);
  expect(quantities()).toEqual(["3", "4"]);
});

const paths = () => sent.map((row) => row.path.replace(/.*orders/, ""));

test("заказ отменили с незаписанной правкой: о «сделанном шаге» окно не пишет", async () => {
  await open();
  await act(async () => button(t.orders.actions.cancel).click());
  await type("3");
  const last = [...document.querySelectorAll<HTMLElement>("dialog button")].findLast(
    (item) => item.textContent === t.orders.actions.cancel,
  )!;
  await act(async () => last.click());
  expect(paths()).toEqual(["/7/cancel"]);
  server = { ...server, stage: "cancelled", version: "v2" };
  await act(async () => answers[0].done(order()));
  expect(paths()).toEqual(["/7/cancel", "/7"]);
  await act(async () => answers[1].fail(new ApiError(409, "bad_stage")));
  await wait(0);
  expect(document.body.textContent).not.toContain(t.stepGone);
  expect(reads).toBe(1);
});

test("правка под чужой заменой уходит со старой версией и чужое не стирает", async () => {
  await open();
  await act(async () => button(t.orders.actions.submit).click());
  expect(paths()).toEqual(["/7/submit"]);
  await type("3"); // человек правит, пока отправка идёт
  server = { ...server, quantity: "50.000", version: "v9" };
  await act(async () => answers[0].fail(new ApiError(409, "changed_elsewhere")));
  await wait(0);
  expect(sent.map((row) => row.seen)).toEqual(["v1", "v1"]);
  await act(async () => answers[1].fail(new ApiError(409, "changed_elsewhere")));
  await wait(6000);
  expect(sent).toHaveLength(2);
  expect(amount().value).toBe("50");
  expect(document.body.textContent).toContain(t.orders.changedElsewhere);
});

test.each([
  ["Глазурь", 0],
  ["Соль", 1],
])("убранная строка «%s» возвращается на своё место с количеством", async (name, place) => {
  twin = true;
  await open();
  await type("35");
  const list = () =>
    [...document.querySelectorAll(".order-lines > li")].map((row) =>
      row.className === "order-line" ? row.querySelector("b")?.textContent : "вернуть",
    );
  const label = t.orders.remove(name);
  await act(async () => document.querySelector<HTMLElement>(`[aria-label="${label}"]`)!.click());
  expect(list()).toEqual(place === 0 ? ["вернуть", "Соль"] : ["Глазурь", "вернуть"]);
  const row = document.querySelector(".undo-row")!;
  expect(row.textContent).toContain(t.undo.line(name));
  await act(async () => row.querySelector("button")!.click());
  expect(list()).toEqual(["Глазурь", "Соль"]);
  expect(amount().value).toBe("35");
  await wait(1000);
  expect(sent.at(-1)?.body.lines?.map((line) => line.quantity)).toEqual(["35", "1"]);
});

test("заказ из 1 строки: убранная строка тоже возвращается", async () => {
  await open();
  const label = t.orders.remove("Глазурь");
  await act(async () => document.querySelector<HTMLElement>(`[aria-label="${label}"]`)!.click());
  expect(document.body.textContent).toContain(t.orders.noLines);
  await act(async () => document.querySelector<HTMLElement>(".undo-row button")!.click());
  expect(amount().value).toBe("2");
  expect(document.querySelector(".undo-row")).toBeNull();
});

test("товар добавили снова: «Вернуть» уходит, двух одинаковых строк не будет", async () => {
  frequent = [{ product_id: 9, name: "Глазурь", orders: 3, packs: null, quantity: "1" }];
  await open();
  const label = t.orders.remove("Глазурь");
  await act(async () => document.querySelector<HTMLElement>(`[aria-label="${label}"]`)!.click());
  expect(document.querySelectorAll(".undo-row")).toHaveLength(1);
  await act(async () => document.querySelector<HTMLElement>(".order-frequent button")!.click());
  expect(document.querySelectorAll(".order-line")).toHaveLength(1);
  expect(document.querySelector(".undo-row")).toBeNull();
});
