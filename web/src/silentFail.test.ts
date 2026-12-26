// @vitest-environment jsdom
// Сбой был виден только в закрытом окне (T62, круг 80): сообщение не ушло, 1С ответила на запрос
// акта, сайт не отдаёт заявки, сводка не ушла. Теперь об этом говорит «Мой день».
import { act, createElement } from "react";
import type { ComponentType, ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { troublePlace, troubleText } from "./backups";
import { nothingToday } from "./dayViews";
import { formatMoment } from "./format";
import { MenuCodes, OpenClient, OpenSection, StartView } from "./nav";
import ActPart from "./sections/ActPart";
import Chat from "./sections/Chat";
import MyDay from "./sections/MyDay";
import Site from "./sections/Site";
import { errorText, t } from "./strings";
import type { RoleDay } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-24T05:10:00Z";
const API = "/api/v1";
const net = vi.hoisted(() => ({
  answers: {} as Record<string, unknown>,
  poll: {} as object,
  asked: [] as string[],
  posts: [] as string[],
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string, query: object = {}) => {
    net.asked.push(`${path} ${JSON.stringify(query)}`);
    return path in net.answers ? Promise.resolve(net.answers[path]) : new Promise(() => undefined);
  },
  postJson: (path: string) => {
    net.posts.push(path);
    return Promise.resolve(path.endsWith("/poll") ? net.poll : { seen: true });
  },
}));

// Экран, на котором строка видна не сразу: до неё надо прокрутить.
let show = (): unknown => undefined;
class Watcher {
  live = true;
  constructor(run: (rows: { isIntersecting: boolean }[]) => void) {
    run([{ isIntersecting: false }]);
    show = () => this.live && run([{ isIntersecting: true }]);
  }
  observe() {}
  disconnect() {
    this.live = false;
  }
}

const opened = vi.fn();
const card = vi.fn();
let root: Root;
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  Object.assign(net, { answers: {}, poll: {}, asked: [], posts: [] });
  opened.mockClear();
  card.mockClear();
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

const me = { menu: ["my_day", "chat", "clients", "site", "console"], actions: [], permissions: [] };
const draw = (screen: unknown, props: object, start: string | null = null) =>
  act(async () => {
    const page: ReactNode = createElement(screen as ComponentType<object>, props);
    const menu = createElement(MenuCodes.Provider, { value: me.menu }, page);
    const view = createElement(StartView, { value: start }, menu);
    const open = createElement(OpenClient.Provider, { value: card }, view);
    root.render(createElement(OpenSection.Provider, { value: opened }, open));
  });
const day = (role: object) => {
  net.answers[`${API}/today`] = { sales: true, money: null, exchange: null, risk: null, ...role };
  return draw(MyDay, { me: { ...me, actions: ["chat.work"] } });
};
const block = (title: string) =>
  [...document.querySelectorAll(".day-block")].find((one) =>
    one.querySelector("h2")!.textContent!.startsWith(title),
  );
const press = (name: string, box: ParentNode = document) =>
  act(async () =>
    [...box.querySelectorAll<HTMLElement>("button")]
      .find((one) => one.textContent!.trim() === name)!
      .click(),
  );
const text = () => document.body.textContent!;

const quiet = { count: 0, late: 0, norm_minutes: 10, items: [] };

test("сообщение не ушло: день говорит об этом и ведёт к этим диалогам", async () => {
  await day({ dialogs: quiet, stuck: 2 });
  const dialogs = block(t.roleDay.dialogs)!;
  expect(dialogs.querySelector(".late-line")!.textContent).toBe(t.roleDay.stuck(2));
  await press(t.roleDay.openStuck, dialogs);
  expect(opened).toHaveBeenLastCalledWith("chat", "stuck");
});

test.each([0, undefined])("все сообщения ушли (%s): лишней строки нет", async (stuck) => {
  await day({ dialogs: quiet, stuck });
  expect(block(t.roleDay.dialogs)).toBeDefined();
  expect(text()).not.toContain(t.roleDay.openStuck);
});

// Новичка ещё не добавили на номер (круг 103): «Все клиенты получили ответ» успокаивало зря.
test("человека нет на номере: день говорит об этом, а не «всем ответили»", async () => {
  await day({ dialogs: { ...quiet, no_number: true } });
  expect(block(t.roleDay.dialogs)!.textContent).toContain(t.roleDay.noNumber);
  expect(text()).not.toContain(t.roleDay.dialogsNone);
});

const dialog = (id: number, more: object = {}) => ({
  ...{ id, channel_id: 1, channel: "Отдел", channel_kind: "whatsapp", address: "", phone: "" },
  ...{ title: `Клиент ${id}`, client_id: null, client: "", is_personal: false, is_staff: false },
  ...{ human_only: false, unread: 0, last_at: AT, last_text: "Цена", last_kind: "text" },
  ...{ lead: false, ...more },
});

test("список диалогов: отказ стоит у строки, отбор открывается сразу", async () => {
  const rows = [dialog(1, { stuck: "failed" }), dialog(2, { stuck: "unsure" }), dialog(3)];
  net.answers[`${API}/chat/dialogs`] = { items: rows, total: 3, waiting: 0 };
  const start = { id: null, text: "", kind: "stuck" };
  await draw(Chat, { me: { ...me, actions: ["chat.work"] }, start });
  const marks = [...document.querySelectorAll(".chat-row")].map(
    (row) => row.querySelector(".row-lead.stuck")?.textContent ?? "",
  );
  expect(marks).toEqual([t.chatStatus.failed, t.chatStatus.unsure, ""]);
  const filter = document.querySelector<HTMLSelectElement>(
    `select[aria-label="${t.chat.kindLabel}"]`,
  )!;
  expect(filter.selectedOptions[0].textContent).toBe(t.chat.kinds.stuck);
  expect(net.asked.find((one) => one.startsWith(`${API}/chat/dialogs`))).toContain("stuck");
});

test("неотправленных нет: экран говорит это, а не «ничего не найдено»", async () => {
  net.answers[`${API}/chat/dialogs`] = { items: [], total: 0, waiting: 0 };
  const start = { id: null, text: "", kind: "stuck" };
  await draw(Chat, { me: { ...me, actions: ["chat.work"] }, start });
  expect(text()).toContain(t.chat.allSent);
});

const news = [
  { id: 5, client_id: 7, client: "Пекарня", status: "done", number: "12", error: "" },
  { id: 6, client_id: 8, client: "Кафе", status: "failed", number: "", error: "closed_period" },
];
const ready = (fresh: boolean) => ({
  in_onec: true,
  items: [
    { id: 5, start: "2026-01-01", end: "2026-12-24", status: "done", number: "12", error: "" },
  ].map((row) => ({ ...row, created_at: AT, done_at: AT, fresh })),
});

test("1С ответила на запрос акта: строка дня открывает файл, увидели — строка уходит", async () => {
  net.answers[`${API}/clients/7/act-state`] = ready(true);
  await day({ dialogs: quiet, acts: news });
  const rows = [...block(t.roleDay.acts)!.querySelectorAll("li")];
  expect(rows.map((row) => row.querySelector("b")!.textContent)).toEqual(["Пекарня", "Кафе"]);
  expect(rows[0].querySelector("small.late")).toBeNull();
  expect(rows[1].querySelector("small.late")!.textContent).toBe(
    t.clients.acts.status.failed(t.clients.acts.reasons.closed_period),
  );
  const reads = () => net.asked.filter((one) => one.startsWith(`${API}/today `)).length;
  const before = reads();
  await act(async () => rows[0].querySelector("button")!.click());
  const file = document.querySelector<HTMLAnchorElement>("dialog .act-list a")!;
  expect(file.getAttribute("href")).toBe(`${API}/clients/7/acts/5/file?view=1`);
  expect([file.target, file.textContent]).toEqual(["_blank", t.open]); // во вкладке и печатают
  expect(net.posts).toEqual([`${API}/clients/7/acts/seen`]);
  expect(reads()).toBe(before + 1);
  // Следующий шаг — написать клиенту или открыть его карточку.
  await press(t.clients.openCard, document.querySelector("dialog")!);
  expect(card).toHaveBeenLastCalledWith(7);
});

test("карточка клиента длинная: ответ 1С прочитан, когда до него докрутили", async () => {
  vi.stubGlobal("IntersectionObserver", Watcher);
  vi.useFakeTimers();
  net.answers[`${API}/clients/7/act-state`] = ready(true);
  await draw(ActPart, { clientId: 7 });
  expect(net.posts).toEqual([]);
  await act(async () => void show());
  expect(net.posts).toEqual([`${API}/clients/7/acts/seen`]);
  // Карточка перечитала акты: отметка уже стоит, второй раз она не уходит.
  net.answers[`${API}/clients/7/act-state`] = ready(false);
  await act(async () => void (await vi.advanceTimersByTimeAsync(21_000)));
  await act(async () => void show());
  expect(net.posts).toHaveLength(1);
  vi.useRealTimers();
});

test("старый акт отметку не шлёт", async () => {
  net.answers[`${API}/clients/7/act-state`] = ready(false);
  await draw(ActPart, { clientId: 7 });
  expect(document.querySelectorAll(".act-list li")).toHaveLength(1);
  expect(net.posts).toEqual([]);
});

test("актов нет — блока нет; с актом день директора не «без дел»", async () => {
  await day({ dialogs: quiet, acts: [] });
  expect(block(t.roleDay.acts)).toBeUndefined();
  const role = { sales: false, acts: [] } as unknown as RoleDay;
  expect(nothingToday(role, 0)).toBe(true);
  expect(nothingToday({ ...role, acts: news as RoleDay["acts"] }, 0)).toBe(false);
});

test("сайт молчит и сводка не ушла: строка ведёт туда, где это чинят", async () => {
  const trouble = (kind: string, at: string | null = null) => ({ kind, free: null, at });
  await day({
    troubles: [trouble("site_leads", AT), trouble("summary"), trouble("certificate", AT)],
  });
  const lines = [...document.querySelectorAll(".alert-line")];
  expect(lines[0].textContent).toContain(t.roleDay.siteSilent(formatMoment(AT)));
  expect(lines[1].textContent).toContain(t.roleDay.summaryFailed);
  await act(async () => lines[0].querySelector("button")!.click());
  expect(opened).toHaveBeenLastCalledWith("site", "leads");
  await act(async () => lines[1].querySelector("button")!.click());
  expect(opened).toHaveBeenLastCalledWith("console", "summary");
  expect(lines[2].querySelector("button")).toBeNull();
  expect(troublePlace("disk")).toEqual(["console", "health", t.menu.console]);
  // Сайт ещё ни разу не ответил: дня у беды нет.
  expect(troubleText(trouble("site_leads"))).toMatch(/не\u00a0приходят\. Клиенты/);
});

test("фоновое задание падает: строка называет его и ведёт в консоль", async () => {
  const jobs = ["payments.sync", "orders.reserve"];
  await day({ troubles: [{ kind: "job_fails", free: null, at: AT, jobs }] });
  const line = document.querySelector(".alert-line")!;
  const names = jobs.map((kind) => t.jobKinds[kind]);
  expect(line.textContent).toContain(t.roleDay.jobFails(names, formatMoment(AT)));
  expect(line.textContent).toContain(`«${names[1]}».`);
  await act(async () => line.querySelector("button")!.click());
  expect(opened).toHaveBeenLastCalledWith("console", "health");
});

test("CRM стояла: строка называет оба времени и ведёт в консоль", async () => {
  const until = "2026-12-20T12:34:00Z";
  await day({ troubles: [{ kind: "stood", free: null, at: AT, until }] });
  const line = document.querySelector(".alert-line")!;
  expect(line.textContent).toContain(t.roleDay.stood(formatMoment(AT), formatMoment(until)));
  await act(async () => line.querySelector("button")!.click());
  expect(opened).toHaveBeenLastCalledWith("console", "health");
});

test("автосообщения: не ушло — отдельное число, ноль не называется", () => {
  expect(t.campaigns.autoStats(3, 1, 30, 2)).toBe(
    "За 30\u00a0дней: отправлено\u00a03, не\u00a0ушло\u00a02, пропущено\u00a01",
  );
  expect(t.campaigns.autoStats(3, 1, 30)).not.toContain("не\u00a0ушло");
});

const site = {
  ...{ url: "https://aae.example.kz", key_set: true, price_type_id: null, price_types: [] },
  draft: { layout: "palette", contacts: {}, company: {}, texts: {}, cats: [], products: [] },
  ...{ problems: [], unpublished: [], draft_at: null, draft_by: "", draft_by_agent: false },
  ...{ version: null, versions: [], pushed_at: null, push_error: "", leads_at: null },
  ...{ leads_error: "site_unreachable", can_publish: true, can_settings: true, photos: [] },
  ...{ crm: {}, schema: { fields: [], company: [], contacts: [] } },
};

test("«Забрать заявки»: сайт не ответил — причина, а не «Новых заявок нет»", async () => {
  net.answers = { [`${API}/site`]: site, [`${API}/site/leads`]: [] };
  await draw(Site, {}, "leads");
  const errors = () =>
    [...document.querySelectorAll(".error")].map((one) => one.textContent!.trim());
  expect(errors()).toEqual([errorText("site_unreachable")]);
  net.poll = { new: 0, leads: [], at: null, error: "site_key_wrong" };
  await press(t.site.leadsPoll);
  expect(net.posts).toEqual([`${API}/site/leads/poll`]);
  expect(errors()).toEqual([errorText("site_key_wrong")]);
  expect(text()).not.toContain(t.site.leadsTaken(0));
  // Сайт снова отвечает: причина уходит, видно время и итог.
  net.poll = { new: 0, leads: [], at: AT, error: "" };
  await press(t.site.leadsPoll);
  expect(errors()).toEqual([]);
  expect(text()).toContain(t.site.leadsTaken(0));
  expect(text()).toContain(formatMoment(AT));
  // Заявки пришли, а отметка «получено» до сайта не дошла: видно и то, и другое.
  net.poll = { new: 2, leads: [], at: AT, error: "site_unreachable" };
  await press(t.site.leadsPoll);
  expect(text()).toContain(t.site.leadsTaken(2));
  expect(errors()).toEqual([errorText("site_unreachable")]);
});
