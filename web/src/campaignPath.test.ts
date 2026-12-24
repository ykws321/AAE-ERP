// Путь кампании: маркетолог собирает, РОП решает (T62, круг 74). РОП мог только остановить рассылку,
// и автор не знал почему; прошлую кампанию собирали заново; нули получателей не объясняли, что делать.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { GoView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const c = t.campaigns;
const base = {
  ...{ id: 1, name: "Новый год", segment: "city", city: "Алматы", product_id: null, product: "" },
  ...{ group: "", group_without: "", channel_id: 5, channel: "Номер 5", text: "Глазурь пришла" },
  ...{ text_b: "", subject: "", channel_kind: "whatsapp", origin: "", size: 128, control_size: 0 },
  ...{ sent: 0, created_by: "Проба", created_at: "2026-12-23T05:00:00Z", approved_by: "" },
  ...{ updated_at: "2026-12-23T05:00:00Z", started_at: null, finished_at: null, return_note: "" },
  results: { sent: 0, control: 0, skipped: 0, variants: [] },
};
const net = vi.hoisted(() => ({
  row: {} as Record<string, unknown>,
  work: true,
  preview: {} as Record<string, unknown>,
  posts: [] as [string, unknown, string | undefined][],
}));

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/setup"))
      return Promise.resolve({
        ...{ segments: ["all", "city"], groups: [], stop_line: "Стоп", can_approve: false },
        channels: [{ id: 5, title: "Номер 5", kind: "whatsapp", limit: 50, sent_today: 0 }],
        can_work: net.work,
      });
    if (/campaigns.[12]$/.test(path)) return Promise.resolve(net.row);
    return Promise.resolve({ items: [net.row], counts: {} });
  },
  postJson: (path: string, body: unknown, seen?: string) => {
    const what = path.split("/campaigns")[1];
    if (what === "/preview") return Promise.resolve(net.preview);
    net.posts.push([what, body, seen]);
    const moved = { "/1/return": "draft", "/1/launch": "running", "/1/stop": "stopped" }[what];
    if (moved) net.row = { ...net.row, status: moved, actions: [] };
    return Promise.resolve(moved ? net.row : { ...net.row, id: 2 });
  },
}));

const asked = vi.hoisted(() => [] as unknown[]);
vi.mock("./ask", async (load) => ({
  ...(await load<typeof import("./ask")>()),
  askFirst: (question: unknown) => Promise.resolve(asked.push(question) > 0),
}));

let root: Root;
let went: string[];

beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  Object.assign(net, { work: true, posts: [] });
  net.preview = { segment: 60, no_consent: 0, no_dialog: 0, recipients: 27, control: 0, ab: false };
  went = [];
  asked.length = 0;
});

afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

async function open(row: Record<string, unknown>) {
  net.row = { ...base, actions: [], ...row };
  const { default: Campaigns } = await import("./sections/Campaigns");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const go = (view: string) => void went.push(view);
  await act(async () =>
    root.render(createElement(GoView.Provider, { value: go }, createElement(Campaigns))),
  );
}

const text = () => document.querySelector("dialog")?.textContent ?? "";
const button = (label: string) =>
  [...document.querySelectorAll("button")].filter((item) => item.textContent?.trim() === label);
const press = (label: string, at = 0) => act(async () => button(label)[at].click());
const card = () => act(async () => document.querySelector<HTMLElement>(".campaign-card")!.click());

async function type(field: HTMLTextAreaElement, value: string) {
  const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!;
  await act(async () => {
    set.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

test("РОП возвращает кампанию с причиной, и список встаёт на черновики", async () => {
  await open({ status: "approval", actions: ["approve", "return", "stop"] });
  await card();
  // До решения отправлено «0 из 128» и пустой «Результат» ничего не говорили.
  expect(text()).not.toContain(c.size(0, 128));
  expect(text()).not.toContain(c.results);
  expect(button(c.repeat)).toHaveLength(0);
  await press(c.giveBack);
  const [, send] = button(c.giveBack);
  expect(send.disabled).toBe(true);
  await type(document.querySelector("dialog textarea")!, "Скидку не обещаем");
  expect(send.disabled).toBe(false);
  await press(c.giveBack, 1);
  expect(net.posts).toEqual([["/1/return", { note: "Скидку не обещаем" }, base.updated_at]]);
  expect(went).toEqual(["draft"]);
  expect(document.querySelectorAll("dialog")).toHaveLength(1);
});

test("автор видит причину в карточке и в окне", async () => {
  await open({ status: "draft", return_note: "Скидку не обещаем", actions: ["edit", "launch"] });
  const note = `${c.returned}: Скидку не обещаем`;
  expect(document.querySelector(".campaign-card")!.textContent).toContain(note);
  await card();
  expect(document.querySelector("dialog .order-note")!.textContent).toBe(note);
});

test("прошлую кампанию повторяют: новый черновик с её сегментом и текстом", async () => {
  await open({ status: "done", sent: 128 });
  await card();
  expect(text()).toContain(c.size(128, 128));
  await press(c.repeat);
  await press(c.save);
  const [[path, body]] = net.posts;
  expect(path).toBe(""); // новая кампания, прошлая не меняется
  expect(body).toMatchObject({
    ...{ name: c.repeatName("Новый год"), segment: "city", city: "Алматы" },
    ...{ text: "Глазурь пришла", channel_id: 5 },
  });
});

test("лишний черновик убирают: окно закрыто, список остаётся на черновиках", async () => {
  await open({ status: "draft", size: 0, actions: ["edit", "launch", "stop"] });
  await card();
  await press(c.drop);
  expect(asked).toEqual([c.dropAsk]);
  expect(net.posts).toEqual([["/1/stop", {}, undefined]]);
  expect(went).toEqual([]);
  expect(document.querySelector("dialog")).toBeNull();
});

test("кампания идёт: «Остановить» спрашивает о рассылке, список встаёт на «Остановлены»", async () => {
  await open({ status: "running", actions: ["stop"] });
  await card();
  expect(text()).toContain(c.noResults);
  await press(c.stop);
  expect(asked).toEqual([c.stopAsk]);
  expect(went).toEqual(["stopped"]);
  expect(text()).toContain(c.nothingSent);
});

test("убранный черновик не пишет «отправлено 0 из 0»", async () => {
  await open({ status: "stopped", size: 0 });
  expect(document.querySelector(".campaign-progress")).toBeNull();
  await card();
  expect(text()).not.toContain(c.props.size);
});

test("кто кампаний не готовит, повтора не видит", async () => {
  net.work = false;
  await open({ status: "stopped" });
  await card();
  expect(text()).toContain(base.text);
  expect(button(c.repeat)).toHaveLength(0);
});

test("нет согласий — форма говорит, где их записывают", async () => {
  await open({ status: "draft" });
  await press(c.newButton);
  expect(text()).toContain(c.textHint);
  expect(text()).not.toContain(c.consentHint);
  await act(async () => root.unmount());
  net.preview = { ...net.preview, segment: 0, recipients: 0 };
  await open({ status: "draft" });
  await press(c.newButton);
  expect(text()).toContain(c.consentHint);
  await act(async () => root.unmount());
  net.preview = { ...net.preview, segment: 40, no_consent: 13 };
  await open({ status: "draft" });
  await press(c.newButton);
  expect(text()).toContain(c.consentHint);
});

test("сообщения кампании не ушли: «Результат» это говорит, а не обещает результат", async () => {
  const none = { delivered: null, read: null, replied: null, conversion: null, revenue: "0" };
  const results = { ...base.results, ...none, pending: 0, lost: 4 };
  await open({ status: "running", actions: ["stop"], sent: 4, results });
  await card();
  const tile = (name: string) =>
    [...document.querySelectorAll(".campaign-results .stat-tile")]
      .find((one) => one.querySelector("span")!.textContent === name)
      ?.querySelector("b")!.textContent;
  expect(text()).not.toContain(c.noResults);
  expect(tile(c.metrics.lost)).toBe("4");
  // Все ушли: лишней плитки «Не ушло 0» нет.
  await act(async () => root.unmount());
  await open({ status: "running", actions: ["stop"], results: { ...results, sent: 4, lost: 0 } });
  await card();
  expect(tile(c.metrics.sent)).toBe("4");
  expect(tile(c.metrics.lost)).toBeUndefined();
});
