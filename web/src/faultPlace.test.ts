// Ошибка действия в окне стоит у своей кнопки (T62, круг 42). Раньше она вставала вверху окна:
// «Выберите отзыв клиента» — а сам отзыв и кнопка оставались ниже экрана.
import { act, createElement } from "react";
import type { ReactElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, test, vi } from "vitest";
import { setAsker } from "./ask";
import type { Question } from "./ask";
import type { Me } from "./api";
import css from "./sections.css?raw";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const files = import.meta.glob<string>(["./sections/*.tsx", "./App.tsx", "./ui.tsx"], {
  query: "?raw",
  import: "default",
  eager: true,
});

// Начало окна берётся просмотром вперёд: иначе соседнее окно попадало в прошлое и не проверялось.
const windows = (text: string) => [
  ...text.matchAll(/<Modal\b(?:[^>]|=>)*?>\n(?=([\s\S]{0,900}))/g),
];

// Окна, где первой строкой стоит ошибка без «Повторить»: это ошибка действия, а не чтения.
function onTop(text: string): string[] {
  return windows(text)
    .map((match) => match[1].split("</Modal>")[0].split("\n").slice(0, 4))
    .flatMap((lines) => lines.filter((line) => /<ErrorLine(?![^>]*onRetry)/.test(line)));
}

const COMPONENT = /^(?:export default |export )?function (\w+)[\s\S]*?^\}$/gm;

// Действия, у которых нет своей строки ошибки: отказ сервера человек не увидит. Окну с полосой
// действий строка у каждой кнопки не нужна: отказ стоит в полосе.
function silent(file: string): string[] {
  // Карточка со своей строкой ошибки в том же файле сюда не относится.
  const text = file.replace(COMPONENT, (part) =>
    /<(?:ErrorLine(?![^>]*onRetry)|NoteLine)/.test(part) && !/Fault/.test(part) ? "" : part,
  );
  const calls = /<ActionBar\b/.test(text)
    ? []
    : text.matchAll(/\b(?:send|step|run|act|onSend)\(\s*"([^"]*)"/g);
  const asked = [...calls].map((m) => m[1]);
  const direct = [...text.matchAll(/(?:setFault\(\{ at: |refusal\()"([^"]*)"/g)].map((m) => m[1]);
  // У строки списка место составное: at={`decide/${имя}`}.
  const places = ['at="$"', 'at="$/', "at={`$/"];
  return [...new Set([...asked, ...direct])].filter(
    (at) => !places.some((place) => text.includes(place.replace("$", at))),
  );
}

// Строка ошибки над полосой действий: окно прыгало к ней, а полоса и так всегда на экране.
const overBar = (text: string) =>
  text.match(
    /<ErrorLine(?![^>]*onRetry)[^\n]*\n(?:\s*\{\/\*.*\*\/\}\n)?(?:\s*\{\w+ && \(\n)?\s*<\w*Action(?:Bar|s)\b/g,
  ) ?? [];

// Экран со списком (круг 45): отказ кнопки из строки стоял вверху списка. Ищем в 1 компоненте
// строку ошибки действия, а под ней — список, чьи строки что-то записывают.
// «Показать ещё» (busy={list.busy}) только читает: это не запись.
const RECORDS =
  /disabled=\{(?:props\.)?busy|busy=\{(?!list\.)|on(?:Decide|Save|Archive|Act|Change)=|void \w+\(/;
function overList(text: string): string[] {
  return [...text.matchAll(COMPONENT)].flatMap(([body, name]) =>
    [...body.matchAll(/<(?:ErrorLine(?![^>]*onRetry)|NoteLine)/g)]
      .map((line) => body.slice(line.index))
      .filter((rest) =>
        [...rest.matchAll(/\.map\(\(\w+(?:, \w+)?\) =>/g)].some((list) =>
          RECORDS.test(rest.slice(list.index, list.index + 2600)),
        ),
      )
      .map(() => name),
  );
}

describe("сторож места ошибки", () => {
  it("плохой вход пойман", () => {
    const bad =
      "<Modal title={x} wide>\n  {item && error && <ErrorLine text={error} />}\n  <p />\n";
    expect(onTop(bad)).toHaveLength(1);
    expect(onTop(`<Modal title={y}>\n  <p />\n</Modal>\n${bad}`)).toHaveLength(1);
    expect(onTop(bad.replace("error} />", "error} onRetry={retry} />"))).toEqual([]);
    expect(silent('void send("/owner", {});')).toEqual(["/owner"]);
    expect(silent('void send("/owner", {}); <FaultLine fault={fault} at="/owner" />')).toEqual([]);
    expect(silent('void act("decide", body); at={`decided/${id}`}')).toEqual(["decide"]);
    expect(silent('void act("decide", body); at={`decide/${id}`}')).toEqual([]);
    const head = 'function Head() {\n  void run("save", work);\n  <NoteLine note={note} />\n}\n';
    expect(silent(head)).toEqual([]);
    expect(silent(head.replace("<NoteLine note={note} />", "<p />"))).toEqual(["save"]);
  });

  it("над списком с кнопками в строках ошибки действия нет", () => {
    const bad =
      "function Rows() {\n  {error && <ErrorLine text={error} />}\n  {rows.map((row) => (\n" +
      "    <button disabled={busy} />\n  ))}\n}";
    expect(overList(bad)).toEqual(["Rows"]);
    expect(overList(bad.replace("error} />", "error} onRetry={retry} />"))).toEqual([]);
    expect(overList(bad.replace("<button disabled={busy} />", "<b />"))).toEqual([]);
    expect(overList(bad.replace("<ErrorLine text={error}", "<NoteLine note={note}"))).toEqual([
      "Rows",
    ]);
    const found = Object.entries(files).flatMap(([file, text]) =>
      overList(text).map((name) => `${file.split("/").at(-1)} ${name}`),
    );
    // Здесь строка стоит сразу под своей кнопкой, а список под ней — другой блок. Лента
    // переписки держит строку на виду над лентой: у сообщения нет места под ошибку.
    expect(found.sort()).toEqual([
      "Chat.tsx Feed",
      "ClientCard.tsx ClientCard",
      "ClientCard.tsx ClientCard",
      // «Новый файл стоит на месте прежнего»: строка вверху нового окна, а не у строки списка.
      "Documents.tsx FileEditor",
      "OrderWindow.tsx ActionWindow",
      // Строку собирает refused(at), а стоит она у кнопки с этим местом (quality.test.ts).
      "OrderWindow.tsx OrderWindow",
      "PriceIndustries.tsx Hints",
      "Site.tsx ProductForm",
      "WriteButton.tsx WriteButton",
    ]);
  });

  it("ни в одном окне ошибка действия не стоит вверху", () => {
    const all = Object.entries(files);
    expect(all.reduce((sum, [, text]) => sum + windows(text).length, 0)).toBeGreaterThan(40);
    expect(all.flatMap(([file, text]) => onTop(text).map((line) => file + line))).toEqual([]);
  });

  it("у окна с полосой действий отказ стоит в самой полосе", () => {
    const bad = "{error && <ErrorLine text={error} />}\n  <ActionBar busy fault={error} />";
    expect(overBar(bad)).toHaveLength(1);
    expect(overBar(bad.replace("<ActionBar", "{row && (\n  <CampaignActions"))).toHaveLength(1);
    expect(overBar(bad.replace("\n", "\n  <p />\n"))).toEqual([]);
    expect(Object.entries(files).filter(([, text]) => overBar(text).length > 0)).toEqual([]);
    const bars = Object.values(files).flatMap(
      (text) => text.match(/<(?:ActionBar|OrderActions|CampaignActions)\b[\s\S]*?\/>/g) ?? [],
    );
    // Просмотр документа только читает: отказывать там нечему.
    expect(bars).toHaveLength(6);
    expect(bars.filter((bar) => !/fault=\{/.test(bar))).toEqual([
      '<ActionBar busy={false} fault="" items={[fileLink(file)]} />',
    ]);
  });

  it("у каждого действия окон с FaultLine есть своя строка ошибки", () => {
    const users = Object.entries(files).filter(([, text]) => /useState<Fault>/.test(text));
    expect(users.map(([file]) => file).sort()).toEqual([
      "./sections/Access.tsx",
      "./sections/Agent.tsx",
      "./sections/AgentSkills.tsx",
      "./sections/BonusGrids.tsx",
      "./sections/Buyers.tsx",
      "./sections/CatalogQueue.tsx",
      "./sections/Claims.tsx",
      "./sections/Console.tsx",
      "./sections/DealWindow.tsx",
      "./sections/Demand.tsx",
      "./sections/FreeLeads.tsx",
      "./sections/ImportWizard.tsx",
      "./sections/MyDay.tsx",
      "./sections/Numbers.tsx",
      "./sections/OnecPart.tsx",
      "./sections/OrderWindow.tsx",
      "./sections/Pairs.tsx",
      "./sections/Payments.tsx",
      "./sections/PriceCheck.tsx",
      "./sections/PriceIndustries.tsx",
      "./sections/Prices.tsx",
      "./sections/ProfilePart.tsx",
      "./sections/Prospects.tsx",
      "./sections/QualityAsks.tsx",
      "./sections/RoleDay.tsx",
      "./sections/Samples.tsx",
      "./sections/Sessions.tsx",
      "./sections/Site.tsx",
      "./sections/SummaryBlock.tsx",
      "./sections/Unfilled.tsx",
      "./sections/Waits.tsx",
    ]);
    expect(users.flatMap(([file, text]) => silent(text).map((at) => file + at))).toEqual([]);
  });
});

const deal = {
  ...{ id: 4, funnel: "new_client", stage: "lead", result: "open", source: "", title: "" },
  next_stages: ["quality"],
  needs_terms: "",
  closed_chat: null,
  missing: [],
  ...{ client_id: 3, client: "Проба", city: "", owner_id: null, owner: "", facts: {} },
  ...{ tasks: [], events: [], due_at: null, overdue: false },
};
const sample = {
  ...{ id: 6, client: { id: 3, name: "Проба" }, status: "issued", owner: "Дана", note: "" },
  ...{ lines: [], tech_note: "", result: "", result_note: "" },
  ...{ created_at: "2026-12-01T10:00:00Z", issued_at: null, done_at: null },
};
const line = {
  ...{ id: 1, product_id: 2, name: "Проба товар", code: "001", unit: "кг", quantity: "20" },
  ...{ packs: "2", pack_label: "10 кг", price: null, amount: "0", manual: false, missing: false },
  ...{ stock: null, free: null },
};
const order = {
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "reserve", docs: "with", note: "" },
  ...{ price_type_id: null, deferral_days: 0, total: null, checks: [], files: [], history: [] },
  ...{ actions: ["missing"], lines_items: [line] },
};
const fact = { id: 1, field: "needs", value: "глазурь", state: "confirmed", by: "", sources: [] };
const load = { runs: 0, measured: 0, requests: 0, read_seconds: 0, slowest: null };
const onec = {
  ...{ state: "ok", at: null, interval_minutes: 15, slow_limit: null, day: load, week: load },
  ...{ runs: [] },
  warehouses: [1, 2].map((id) => ({ id, name: `Склад ${id}`, base: "main", docs: "", lines: 5 })),
  tokens: [1, 2].map((id) => ({
    ...{ id, name: `ПК ${id}`, base: "main", is_active: true },
    ...{ created_at: "2026-12-01T10:00:00Z", last_seen_at: null },
  })),
};
const hints = {
  ...{ running: false, started_at: null, finished_at: null, error: "", made: 2 },
  items: ["Глазурь", "Специи"].map((group) => ({ group, count: 3, industries: [4], why: "" })),
};
const draft = {
  ...order,
  ...{ id: 8, stage: "draft", actions: ["edit", "submit"] },
  lines_items: [2, 3].map((id) => ({
    ...line,
    ...{ id, product_id: id, name: `Товар ${id}`, stock: "0", free: "0", substitutes: [] },
  })),
};
const asks = [1, 2].map((id) => ({
  ...{ id, dialog_id: id, client_id: id, client: `Клиент ${id}`, name: "мука", product: "" },
  ...{ unit: "кг", text: "Есть мука?", sent_at: "2026-12-01T10:00:00Z" },
}));
const arrived = [1, 2].map((id) => ({
  ...{ id, client_id: id, client: `Клиент ${id}`, product_id: 1, product: "Мука", unit: "кг" },
  ...{ quantity: "5", docs: "with", order_id: null, state: "arrived" },
  ...{ created_at: "2026-12-01T10:00:00Z", arrived_at: null },
}));
const two = [1, 2];
const summary = {
  ...{ on: true, channel_id: 1, channels: [{ id: 1, title: "Отдел", working: true }], max: 9 },
  ...{ people: [{ id: 5, name: "Пятый" }], metrics: ["orders", "sales"] },
  recipients: two.map((id) => ({
    ...{ id, user_id: id, name: `Получатель ${id}`, active: true, phone: "", sent_on: null },
    ...{ metrics: ["orders"], status: "", error: "" },
  })),
};
const telegram = {
  ...{ on: true, token_set: true, bot_name: "bot" },
  links: two.map((id) => ({ id, name: `Чат ${id}`, morning: true, metrics: ["orders"] })),
};
const logins = {
  ...{ limit: 5, window: 15, hours: 24 },
  items: two.map((id) => ({
    ...{ email: `user${id}@example.test`, failures: 9, addresses: 1, locked: true },
    last_at: "2026-12-01T10:00:00Z",
  })),
};
const numbers = {
  ...{ people: [], rules: [] },
  items: two.map((id) => ({
    ...{ id, kind: "whatsapp", title: `Номер ${id}`, phone: "", state: "working", mode: "off" },
    ...{ lead_rule: "owner", owner_id: null, members: [], dialogs: 0, paused: false },
    ...{ pause_reason: "", link_error: "", label: 1, history_progress: null },
    ...{ history_done_at: null, first_today: 0, first_week: 0 },
    ...{ mailing_new_limit: 5, mailing_known_limit: 5 },
  })),
};
const side = (id: number) => ({
  ...{ id, name: `Клиент ${id}`, city: "", contact_person: "", activity: "", status: "" },
  ...{ last_contact_on: null, contacts: [], note: "" },
});
const pairs = {
  total: 2,
  items: two.map((id) => ({
    ...{ id, score: 0.9, reasons: [], needs_head: false },
    ...{ low: side(id * 10), high: side(id * 10 + 1) },
  })),
};
const grids = {
  ...{ people: [], can_edit: true, can_activate: true },
  grids: two.map((id) => ({
    ...{ id, name: `Сетка ${id}`, status: "draft", rules: [], since: null, until: null },
    updated_at: "2026-12-01T10:00:00Z",
  })),
};
let posts: string[] = [];
vi.mock("./api", async (load) => {
  const real = await load<typeof import("./api")>();
  return {
    ...real,
    postJson: (path: string) => {
      posts.push(path);
      return Promise.reject(new Error("нет связи"));
    },
    getJson: (path: string) => {
      if (path.endsWith("/deals/4")) return Promise.resolve(deal);
      if (path.endsWith("/deals/meta"))
        return Promise.resolve({
          funnels: [
            {
              code: "new_client",
              stages: [
                { code: "lead", hours: 1 },
                { code: "quality", hours: 1 },
              ],
            },
          ],
          ...{ facts: [], system_funnels: [], managers: [], people: [], reasons: ["price"] },
        });
      if (path.endsWith("/orders/setup")) return Promise.resolve({ price_types: [], reasons: [] });
      if (path.endsWith("/orders/7")) return Promise.resolve(order);
      if (path.endsWith("/orders/8")) return Promise.resolve(draft);
      if (path.endsWith("/summary/state")) return Promise.resolve(summary);
      if (path.endsWith("/telegram/state")) return Promise.resolve(telegram);
      if (path.endsWith("/console/logins")) return Promise.resolve(logins);
      if (path.endsWith("/console/faults")) return Promise.resolve({ items: [] });
      // Соседние блоки «Состояния» ещё читают: проверяются только «Попытки входа».
      if (/\/console\/(jobs|backup)$/.test(path)) return new Promise(() => undefined);
      if (path.endsWith("/clients/pairs")) return Promise.resolve(pairs);
      if (path.includes("/orders/clients/")) return Promise.resolve({ frequent: [], items: [] });
      if (path.endsWith("/demand/asks")) return Promise.resolve(asks);
      if (path.endsWith("/demand/waiting")) return Promise.resolve(arrived);
      if (path.endsWith("/profile"))
        return Promise.resolve({ state: "ready", built_at: null, messages: 0, facts: [fact] });
      if (path.endsWith("/console/onec")) return Promise.resolve(onec);
      if (path.endsWith("/prices/hints")) return Promise.resolve(hints);
      if (path.endsWith("/plans/grids")) return Promise.resolve(grids);
      return Promise.resolve([]);
    },
  };
});

const me = { menu: [], actions: ["samples.result"], role: "manager" } as unknown as Me;
let root: Root;
beforeEach(() => {
  posts = [];
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});
const show = (screen: ReactElement) => act(async () => root.render(screen));
const button = (label: string) =>
  [...document.querySelectorAll("button")].find((item) => item.textContent === label)!;
const errors = () => [...document.querySelectorAll(".error")];

test("«Записать отзыв» без выбора: строка стоит в форме отзыва, над кнопкой", async () => {
  const { SampleWindow } = await import("./sections/Samples");
  const props = { me, sampleId: 6, sample, onClose: () => undefined };
  await show(createElement(SampleWindow, props as never));
  await act(async () => button(t.samples.saveResult).click());
  expect(posts).toEqual([]);
  expect(errors().map((item) => item.textContent!.trim())).toEqual([t.errors.bad_result]);
  expect(errors()[0].nextElementSibling!.contains(button(t.samples.saveResult))).toBe(true);
});

test("окно сделки: отказ этапа стоит у этапов, отказ задачи — у задач", async () => {
  const { default: DealWindow } = await import("./sections/DealWindow");
  await show(createElement(DealWindow, { me, dealId: 4, onClose: () => undefined }));
  const part = () =>
    errors().map((item) => item.closest("section")!.querySelector("h3")!.innerHTML);
  await act(async () => document.querySelectorAll<HTMLElement>(".stage-step")[1].click());
  expect(posts.at(-1)).toContain("/stage");
  expect(part()).toEqual([t.deals.stage]);
  await act(async () =>
    document.querySelector(".task-add")!.dispatchEvent(new Event("submit", { bubbles: true })),
  );
  expect(posts.at(-1)).toContain("/tasks");
  expect(part()).toEqual([t.deals.tasks]);
});

// Блок с длинным списком (круг 44): строка вверху блока уводила человека от нажатой кнопки.
test("профиль клиента: отказ стоит у «Собрать заново», отказ факта — в его форме", async () => {
  const { default: ProfilePart } = await import("./sections/ProfilePart");
  await show(createElement(ProfilePart, { clientId: 3, canEdit: true }));
  await act(async () => button(t.clientProfile.build).click());
  expect(posts).toEqual(["/api/v1/agent/clients/3/profile"]);
  expect(errors().map((item) => item.parentElement!.className)).toEqual(["profile-buttons"]);
  await act(async () => button(t.clientProfile.add).click());
  await act(async () =>
    document
      .querySelector("form.profile-edit")!
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );
  expect(posts.at(-1)).toContain("/profile/facts");
  expect(errors().map((item) => item.parentElement!.className)).toEqual(["profile-edit"]);
  expect(errors()[0].nextElementSibling!.contains(button(t.clientProfile.save))).toBe(true);
});

test("обмен с 1С: отказ стоит в строке своего склада и своего ключа", async () => {
  setAsker(async () => true);
  const { default: OnecPart } = await import("./sections/OnecPart");
  await show(createElement(OnecPart));
  const row = () => errors().map((item) => item.closest("li")!.querySelector("b")!.textContent);
  const store = document.querySelectorAll<HTMLSelectElement>(".keys select")[1];
  await act(async () => {
    store.value = "both";
    store.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(posts).toEqual(["/api/v1/console/onec/warehouses/2"]);
  expect(row()).toEqual(["Склад 2"]);
  await act(async () => button(t.console.onec.off).click());
  expect(posts.at(-1)).toBe("/api/v1/console/onec/tokens/1/off");
  expect(row()).toEqual(["ПК 1"]);
  vi.unstubAllGlobals();
});

test("подсказка ИИ: отказ стоит у своей рубрики, отказ подбора — у кнопки подбора", async () => {
  const { default: PriceIndustries } = await import("./sections/PriceIndustries");
  const setup = {
    ...{ industries: [], groups: [], price_types: [], names: {}, synced_at: null },
    ...{ can_edit: true, can_send: true, can_discount: true, can_history: true },
  };
  const none = () => undefined;
  await show(createElement(PriceIndustries, { setup, onChanged: none, onReload: none }));
  const second = document.querySelectorAll(".price-hint")[1];
  await act(async () => second.querySelector<HTMLButtonElement>(".actions .ghost")!.click());
  expect(errors()).toHaveLength(1);
  expect(errors()[0].parentElement).toBe(second);
  expect(errors()[0].nextElementSibling!.className).toBe("actions");
  await act(async () => button(t.prices.hintsRun).click());
  expect(errors()).toHaveLength(1);
  expect(errors()[0].previousElementSibling!.contains(button(t.prices.hintsRun))).toBe(true);
});

// Нажать все кнопки с подписью name по очереди: ошибка 1 и стоит в строке своей кнопки.
async function eachRow(name: string, row: string, count: number) {
  const find = () =>
    [...document.querySelectorAll("button")].filter((item) => item.textContent === name);
  expect(find()).toHaveLength(count);
  for (let at = 0; at < count; at += 1) {
    const own = find()[at].closest(row);
    await act(async () => find()[at].click());
    expect(errors()).toHaveLength(1);
    expect(errors()[0].closest(row)).toBe(own);
  }
}

test("«Утренняя сводка»: отказ стоит у своего получателя, чата, выключателя и формы", async () => {
  const { SummaryBlock } = await import("./sections/SummaryBlock");
  const s = t.summary;
  const asked: Question[] = [];
  let agrees = false;
  setAsker(async (question) => {
    asked.push(question);
    return agrees;
  });
  await show(createElement(SummaryBlock, { turn: 0 }));
  // «Убрать» спрашивает (D-237): «Нет» не шлёт запрос, и отказа под строкой нет.
  const remove = [...document.querySelectorAll("button")].find((b) => b.textContent === s.remove)!;
  await act(async () => remove.click());
  expect(asked).toHaveLength(1);
  expect(errors()).toHaveLength(0);
  agrees = true;
  await eachRow(s.remove, "li", 2);
  // 2 выключателя: WhatsApp и Telegram.
  await eachRow(s.turnOff, "li", 2);
  // Метка числа: 2 получателя, форма, где отмечены все числа и нажатие не пишет, и 2 чата.
  const picks = [...document.querySelectorAll("li.summary-row")].map((row) =>
    row.querySelector<HTMLElement>(".metric-picks button[aria-pressed=false]")!,
  );
  expect(picks).toHaveLength(4);
  for (const pick of picks) {
    await act(async () => pick.click());
    expect(errors().map((item) => item.closest("li"))).toEqual([pick.closest("li")]);
  }
  const type = (element: HTMLInputElement | HTMLSelectElement, value: string) =>
    act(async () => {
      const proto = Object.getPrototypeOf(element) as object;
      Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(element, value);
      element.dispatchEvent(new Event("input", { bubbles: true }));
      element.dispatchEvent(new Event("change", { bubbles: true }));
    });
  await type(document.querySelector<HTMLSelectElement>(".summary-add select")!, "5");
  await type(document.querySelector<HTMLInputElement>(".summary-add input")!, "77000000000");
  await eachRow(s.add, ".summary-add", 1);
});

test("«Попытки входа» и «Номера»: отказ стоит в своей строке", async () => {
  setAsker(async () => true);
  const { default: Console } = await import("./sections/Console");
  await show(createElement(Console));
  await eachRow(t.console.unlock, "li", 2);
  const { default: Numbers } = await import("./sections/Numbers");
  const boss = { menu: ["chat"], actions: ["chat.numbers"] } as unknown as Me;
  const props = { me: boss, data: numbers as never, onChange: () => undefined };
  await show(createElement(Numbers, props));
  await eachRow(t.chat.check, "li", 2);
  await eachRow(t.chat.logout, "li", 2);
  vi.unstubAllGlobals();
});

test("«Похожие клиенты»: отказ стоит у своей пары, отказ поиска — у «Искать»", async () => {
  const { default: Pairs } = await import("./sections/Pairs");
  await show(createElement(Pairs, { head: true, onClose: () => undefined }));
  await eachRow(t.pairs.different, "li", 2);
  await eachRow(t.pairs.keep, "li", 4);
  await act(async () => button(t.pairs.scan).click());
  expect(errors()).toHaveLength(1);
  expect(errors()[0].previousElementSibling!.className).toBe("pairs-bar");
});

test("«Мой день»: отказ стоит в карточке, где нажали кнопку", async () => {
  const { AskBlock } = await import("./sections/Demand");
  const { ArrivedBlock } = await import("./sections/Waits");
  const own = () =>
    errors().map((item) => item.closest("article")?.querySelector("b")?.textContent);
  // Карточка листа ожидания держит свой отказ, пока его не повторят: соседняя его не стирает.
  for (const [Block, name, both] of [
    [AskBlock, t.demand.askDrop, ["Клиент 1"]],
    [ArrivedBlock, t.demand.done, ["Клиент 1", "Клиент 2"]],
  ] as const) {
    const parts = { key: name, turn: 0, canWrite: true, onOpen: () => {}, onChanged: () => {} };
    await show(createElement(Block, parts));
    const pressed = [...document.querySelectorAll("button")].filter(
      (item) => item.textContent === name,
    );
    expect(pressed).toHaveLength(2);
    await act(async () => pressed[1].click());
    expect(own()).toEqual(["Клиент 2"]);
    await act(async () => pressed[0].click());
    expect(own()).toEqual(both);
  }
});

test("черновик заказа: отказ сохранения — в полосе действий, отказ строки — в строке", async () => {
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  await show(createElement(OrderWindow, { me, orderId: 8, onClose: () => undefined }));
  const waits = [...document.querySelectorAll("button")].filter(
    (item) => item.textContent === t.demand.wait,
  );
  expect(waits).toHaveLength(2);
  await act(async () => waits[1].click());
  expect(posts).toEqual(["/api/v1/demand/waiting"]);
  expect(errors()).toHaveLength(1);
  expect(errors()[0].closest("li")!.textContent).toContain("Товар 3");
  vi.useFakeTimers();
  await act(async () =>
    document.querySelector<HTMLElement>(`button[aria-label="${t.orders.more}"]`)!.click(),
  );
  await act(async () => vi.advanceTimersByTimeAsync(700));
  vi.useRealTimers();
  expect(posts.at(-1)).toBe("/api/v1/orders/8");
  expect(errors().map((item) => item.parentElement!.className)).toEqual([
    "line-demand",
    "order-actions",
  ]);
  // Ошибка — свой ряд над кнопками. С пределом ширины абзаца она вставала рядом и двигала их.
  expect(css.replace(/\s+/g, " ")).toContain(
    ".order-actions > p.error { flex: 1 0 100%; order: -1; max-width: none;",
  );
});

test("карточка «Товар пришёл»: отказ начинается там же, где кнопки", () => {
  const flat = css.replace(/\s+/g, " ");
  expect(flat).toContain(".arrived-card > p.error { grid-column: 2;");
  expect(flat).toContain(".arrived-actions { display: flex; flex-wrap: wrap; grid-column: 2;");
  expect(flat).toContain(".arrived-actions, .arrived-card > p.error { grid-column: 1 / -1; }");
});

test("строка заказа у склада: количество справа, отметка «Товара нет» последняя", async () => {
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  await show(createElement(OrderWindow, { me, orderId: 7, onClose: () => undefined }));
  const row = document.querySelector(".order-lines.read .order-line")!;
  expect([...row.children].map((item) => item.className.split(" ").at(-1))).toEqual([
    "order-line-name",
    "order-line-qty",
    "order-line-steps",
  ]);
  expect(row.lastElementChild!.textContent).toBe(t.orders.actions.markMissing);
  // На телефоне без цен количество встаёт в 1-й ряд, в правую колонку.
  expect(css.replace(/\s+/g, " ")).toContain(
    ".order-lines.read .order-line:not(:has(.order-line-price)) .order-line-qty { grid-row: 1; grid-column: 3; }",
  );
});

// Строка ошибки стояла внизу длинного окна: «Копия» не вышла, а человек этого не видел (круг 101).
test("сетки бонусов: отказ «Копии» и «Удалить» стоит в строке своей сетки", async () => {
  const { default: BonusGrids } = await import("./sections/BonusGrids");
  await show(createElement(BonusGrids, { today: "2026-12-25", onClose: () => undefined }));
  const press = (name: string, at: number) =>
    act(async () =>
      [...document.querySelectorAll("button")]
        .filter((one) => one.textContent === name)
        [at].click(),
    );
  const rows = () => errors().map((one) => one.closest("li")?.querySelector("b")!.textContent);
  await press(t.bonus.copy, 0);
  expect(rows()).toEqual(["Сетка 1"]);
  setAsker(() => Promise.resolve(true));
  await press(t.bonus.remove, 1);
  setAsker(null);
  expect(posts).toEqual(["/api/v1/plans/grids/1/copy", "/api/v1/plans/grids/2/delete"]);
  expect(rows()).toEqual(["Сетка 2"]);
  // Открыли сетку и вернулись: прежний отказ не ждёт в списке.
  await press(t.bonus.open, 0);
  await press(t.bonus.back, 0);
  expect(errors()).toHaveLength(0);
});
