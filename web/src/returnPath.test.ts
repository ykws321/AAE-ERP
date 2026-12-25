// Путь «клиент перестал покупать» и 3 соседних: прайс, новый сотрудник, справочник
// (T62, круг 75). «Готово» закрывало сигнал без результата, а с кем уже договорились, CRM молчала.
import { act, createElement } from "react";
import type { ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, test, vi } from "vitest";
import { agreedText, needsOutcome } from "./deals";
import { MenuCodes, OpenSection, StartView, ViewsSlot } from "./nav";
import type { SectionViews } from "./nav";
import { t } from "./strings";
import type { TaskItem } from "./types";
import { dropUndo, readUndo } from "./undo";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const DAY = "2099-12-25";
const PAST = "2020-01-02";
let root: Root;
let reads: Record<string, unknown>;
let sent: [string, unknown][];
let asked: string[];
let opened: [string, string | undefined][];
let views: SectionViews | null;

const answer = (body: unknown) =>
  new Response(JSON.stringify(body), { headers: { "content-type": "application/json" } });
const clean = (value: string) => value.replaceAll("\u00a0", " ");
const page = () => clean(document.body.textContent ?? "");
const buttons = (name: string) =>
  [...document.querySelectorAll("button")].filter(
    (item) => clean(item.textContent!.trim()) === clean(name),
  );
const press = (name: string) =>
  act(async () => {
    expect(buttons(name), name).not.toHaveLength(0);
    buttons(name)[0].click();
    await new Promise((done) => setTimeout(done, 0));
  });
const show = (screen: ReactNode, view = "") =>
  act(async () => {
    const start = createElement(StartView, { value: view }, screen);
    const menu = createElement(MenuCodes, { value: ["chat", "clients", "site"] }, start);
    const slot = createElement(ViewsSlot, { value: (next) => void (views = next) }, menu);
    const open = (section: string, place?: string) => void opened.push([section, place]);
    root.render(createElement(OpenSection, { value: open }, slot));
    await new Promise((done) => setTimeout(done, 20));
  });

beforeEach(() => {
  [reads, sent, asked, opened, views] = [{}, [], [], [], null];
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  vi.stubGlobal("matchMedia", (query: string) => ({
    ...{ matches: false, media: query },
    ...{ addEventListener: () => undefined, removeEventListener: () => undefined },
  }));
  vi.stubGlobal("fetch", async (path: string, options?: RequestInit) => {
    const url = path.replace("/api/v1", "").split("?")[0];
    asked.push(url);
    if (options?.method === "POST")
      sent.push([url, typeof options.body === "string" ? JSON.parse(options.body) : null]);
    return answer(reads[url] ?? {});
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  dropUndo();
  vi.unstubAllGlobals();
});

const task = (over = {}) =>
  ({
    ...{ id: 9, deal_id: 5, claim_id: null, client: "Кафе", funnel: "return", kind: "signal" },
    ...{ title: "", due_at: `${DAY}T04:00:00Z`, state: "open", overdue: false, assignee: "" },
    ...{ can_reopen: false, ...over },
  }) as unknown as TaskItem;

describe("возврат клиента", () => {
  it("договорённость словами: впереди, сегодня, день прошёл, заказ в работе", () => {
    const text = (outcome: string, on: string | null, now?: string) =>
      clean(agreedText({ outcome, on }, now));
    expect(text("will_order", "2026-12-25", "2026-12-25")).toBe("Заказ будет 25.12.2026");
    expect(text("will_order", "2026-12-25", "2026-12-26")).toBe(
      "Обещал заказ 25.12.2026. Спросите снова",
    );
    expect(text("postpone", "2026-12-25", "2026-12-24")).toBe("Отложено до 25.12.2026");
    expect(text("postpone", "2026-12-25", "2026-12-26")).toContain("Спросите снова");
    expect(text("ordered", null)).toBe("Заказ в работе");
  });

  it("«Готово» есть у своей задачи и у других воронок, у сигнала — нет", () => {
    expect(needsOutcome(task())).toBe(true);
    expect(needsOutcome(task({ kind: "waiting" }))).toBe(true);
    expect(needsOutcome(task({ kind: "", title: "Позвонить" }))).toBe(false);
    expect(needsOutcome(task({ funnel: "new_client" }))).toBe(false);
  });

  function dealReads(over: object = {}) {
    const stages = [{ code: "signal", minutes: 60 }];
    reads["/deals/meta"] = {
      funnels: ["return", "new_client"].map((code) => ({ code, stages })),
      ...{ system_funnels: [], facts: [], reasons: ["price"], sources: [], people: [] },
    };
    reads["/deals/5"] = {
      ...{ id: 5, client: "Кафе", client_id: 3, funnel: "return", stage: "signal" },
      ...{ next_stages: [], needs_terms: "", closed_chat: null, missing: [], result: "open" },
      ...{ due_at: null, facts: { signals: [] }, events: [], tasks: [task()], ...over },
    };
  }
  async function deal(over: object) {
    dealReads(over);
    const { default: DealWindow } = await import("./sections/DealWindow");
    const me = { id: 1, menu: [], actions: [] } as never;
    await show(createElement(DealWindow, { me, dealId: 5, onClose: () => undefined }));
  }

  it("окно сделки: 1 главная кнопка, без «Готово» и без второго отказа", async () => {
    await deal({ tasks: [task(), task({ id: 10, kind: "", title: "Позвонить" })] });
    expect(buttons(t.deals.done)).toHaveLength(1); // у своей задачи
    expect(buttons(t.deals.lost)).toHaveLength(0);
    expect(buttons(t.deals.wonOther)[0].className).toBe("ghost");
    expect(document.querySelectorAll("button.primary")).toHaveLength(1);
    expect(page()).toContain(clean(t.rhythm.outcomeHint));
    expect(page()).not.toContain(clean(t.rhythm.again));
  });

  it("окно сделки показывает записанный результат", async () => {
    await deal({ facts: { signals: [], outcome: "will_order", on: DAY } });
    expect(page()).toContain("Заказ будет 25.12.2099");
    expect(page()).toContain(clean(t.rhythm.again));
    expect(page()).not.toContain(clean(t.rhythm.outcomeHint));
  });

  it("у другой воронки отказ и главная кнопка на месте", async () => {
    await deal({ funnel: "new_client", tasks: [task({ funnel: "new_client" })] });
    expect(buttons(t.deals.lost)).toHaveLength(1);
    expect(buttons(t.deals.won)[0].className).toBe("primary compact");
    expect(buttons(t.deals.done)).toHaveLength(1);
  });

  const rhythm = (id: number, over = {}) => ({
    ...{ client_id: id, client: `Кафе ${id}`, city: "", orders: 4, last_order_on: PAST },
    ...{ interval_days: 10, threshold_days: 15, expected_on: PAST, days: 40, ratio: "2" },
    ...{ status: "risk", signals: [], owner: "", agreed: null, ...over },
  });

  it("«Мой день»: сигнал ведёт в сделку, договорённость видна вместо риска", async () => {
    dealReads();
    reads["/today"] = { sales: true, answers: [], arrived: 0, asks: 0 };
    reads["/deals/my-day"] = {
      ...{ free: [], terms: [], overdue: [], leads: [], idle: [], due: [], later: 0, open: 2 },
      today: [task(), task({ id: 10, kind: "first", funnel: "new_client" })],
      risk: [rhythm(1), rhythm(2, { agreed: { outcome: "postpone", on: DAY } })],
      totals: { free: 0, terms: 0, overdue: 0, today: 2, leads: 0, idle: 0, due: 0, risk: 2 },
    };
    const { default: MyDay } = await import("./sections/MyDay");
    const me = { id: 1, role: "manager", menu: ["my_day", "clients"], actions: ["deals.work"] };
    await show(createElement(MyDay, { me } as never));
    expect(buttons(t.deals.done)).toHaveLength(1);
    const badges = [...document.querySelectorAll(".task-list .badge")];
    expect(badges.map((item) => clean(item.textContent!))).toEqual([
      t.rhythmStatus.risk,
      t.rhythm.talked,
    ]);
    const lines = badges.map((item) => clean(item.closest("li")!.querySelector("small")!.textContent!)); // prettier-ignore
    expect(lines[0]).toBe("40 дн. без заказа, порог 15 дн.");
    expect(lines[1]).toBe("Отложено до 25.12.2099 · 40 дн. без заказа, порог 15 дн.");
    expect(badges[1].className).not.toContain("status-refused");
    await press(t.rhythm.record);
    expect(sent).toEqual([]); // ничего не закрыто: открылось окно сделки
    expect(document.querySelector("dialog")).toBeTruthy();
  });

  it("«Клиенты»: под риском договорённость стоит вместо статуса", async () => {
    const row = (id: number, agreed: unknown) => ({
      ...{ id, name: `Кафе ${id}`, city: "", contacts: [], lead: false, status: "client" },
      ...{ activity: "", contact_person: "", last_contact_on: null, manager_name: "" },
      ...{ owner_name: "", rhythm: { days: 40, threshold: 15, status: "risk", agreed } },
    });
    const items = [
      ...[row(1, null), row(2, { outcome: "ordered", on: null })],
      row(3, { outcome: "will_order", on: DAY }),
    ];
    reads["/clients"] = { total: 3, cities: [], items };
    const { default: Clients } = await import("./sections/Clients");
    const me = { id: 1, role: "manager", menu: ["clients"], actions: ["deals.work"] } as never;
    await show(createElement(Clients, { me }), "risk");
    const cells = [...document.querySelectorAll(".rows .row .cell-status")];
    expect(cells.map((item) => clean(item.textContent!))).toEqual([
      ...[t.rhythmStatus.risk, "Заказ в работе", t.rhythm.talked],
    ]);
    const lines = [...document.querySelectorAll(".rows .row .cell-name small")];
    const days = "40 дн. без заказа, порог 15 дн.";
    expect(lines.map((item) => clean(item.textContent!))).toEqual([
      ...[days, days, `Заказ будет 25.12.2099 · ${days}`],
    ]);
  });
});

describe("прайс", () => {
  it("слово «прайс» клиенту — 1 раз", () => {
    const text = (title: string) => clean(t.prices.defaultCaption(title, "24.12.2026"));
    expect(text("Прайс AlmatyAgroExport")).toBe(
      "Здравствуйте! Отправляю «Прайс AlmatyAgroExport». Цены на 24.12.2026.",
    );
    expect(text("Для пекарен")).toContain("Отправляю прайс «Для пекарен»");
  });

  const industries = [
    { id: 1, name: "Торты" },
    { id: 2, name: "Хлеб" },
  ];
  const setup = {
    ...{ industries, groups: [], price_types: [], names: {}, synced_at: null },
    ...{ can_edit: true, can_send: true, can_discount: true, can_history: true },
  };
  const open = async (view: string) => {
    reads["/prices/setup"] = setup;
    const { default: Prices } = await import("./sections/Prices");
    await show(createElement(Prices, { me: { id: 1, menu: [], actions: [] } as never }), view);
    await act(async () => void (await new Promise((done) => setTimeout(done, 300))));
  };

  it.each([
    [52, t.prices.emptyNoPrice, t.prices.empty],
    [0, t.prices.empty, t.prices.emptyNoPrice],
  ])("пустой прайс называет причину: без цены %i", async (hidden, seen, not) => {
    const doc = { title: "", industries: [], price_date: null, groups: [], price_types: [] };
    setup.price_types = [{ id: 1, name: "Опт" }] as never;
    reads["/prices/lists"] = [];
    reads["/prices/preview"] = { ...doc, total: 0, hidden };
    await open("build");
    expect(page()).toContain(clean(seen));
    expect(page()).not.toContain(clean(not));
  });

  it("шаблон называет индустрии", async () => {
    const list = (id: number, picked: number[]) => ({
      ...{ id, title: "Опт", spec: { industries: picked }, gone_products: [] },
      ...{ created_by: "Алия", mine: true, updated_at: `${PAST}T04:00:00Z` },
    });
    reads["/prices/lists"] = [list(1, [2]), list(2, [])];
    await open("lists");
    const rows = [...document.querySelectorAll(".price-list-row .file-main")];
    expect(rows.map((row) => row.querySelectorAll("small").length)).toEqual([2, 1]);
    expect(rows[0].textContent).toContain("Для: Хлеб");
  });
});

test("новый сотрудник: окно говорит, что передать и где дать диалоги", async () => {
  const person = (role: string) => ({
    ...{ id: 7, email: "dana@example.kz", first_name: "Дана", last_name: "Демо", role },
    ...{ is_active: true, last_login: null, totp_on: null },
  });
  reads["/users"] = { me: 1, roles: ["manager", "cashier", "agent"], items: [] };
  const { default: Access } = await import("./sections/Access");
  const closed = () => !document.querySelector("dialog");
  async function add(role: string) {
    reads["/users"] = { ...(reads["/users"] as object), ...person(role) };
    await act(async () => {
      const put = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
      for (const field of document.querySelectorAll<HTMLInputElement>("dialog input")) {
        put.call(field, "проба");
        field.dispatchEvent(new Event("input", { bubbles: true }));
      }
    });
    await act(async () => {
      const form = document.querySelector<HTMLFormElement>("dialog form")!;
      form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
      await new Promise((done) => setTimeout(done, 0));
    });
  }
  await show(createElement(Access), "people");
  await press(t.access.add);
  // Роль «Агент» — у программы: человек с ней не войдёт.
  const options = [...document.querySelectorAll("dialog option")].map((item) => item.textContent);
  expect(options).toEqual([t.roles.manager, t.roles.cashier]);
  await add("manager");
  expect(page()).toContain("Дана Демо · Менеджер");
  expect(page()).toContain(clean(t.access.madeLogin("dana@example.kz")));
  expect(page()).toContain(clean(t.access.madeChat));
  await press(t.shell.openPlace(t.chat.numbers));
  expect(opened).toEqual([["chat", "numbers"]]);
  await press(t.access.another);
  const fields = [...document.querySelectorAll<HTMLInputElement>("dialog input")];
  expect(fields.length).toBeGreaterThan(3);
  expect(fields.map((field) => field.value).join("")).toBe("");
  // Окно закрыли крестиком на пустой форме: первый сотрудник в списке уже есть.
  asked = [];
  await act(async () =>
    document.querySelector<HTMLElement>(`dialog [aria-label="${t.close}"]`)!.click(),
  );
  await act(async () => void (await new Promise((done) => setTimeout(done, 10))));
  expect(closed()).toBe(true);
  expect(asked).toEqual(["/users"]);
  await press(t.access.add);
  // Кладовщику и бухгалтеру номер не нужен: строки о диалогах нет.
  await add("cashier");
  expect(page()).toContain(t.access.madeTitle);
  expect(page()).not.toContain(clean(t.access.madeChat));
  await press(t.close);
  expect(closed()).toBe(true);
  expect(sent).toHaveLength(2);
});

describe("справочник", () => {
  const queue = async (view: string) => {
    const { default: CatalogQueue } = await import("./sections/CatalogQueue");
    await show(createElement(CatalogQueue), view);
  };
  const tabs = () => views?.items.map((item) => item.count);

  it("вкладки называют, сколько ждёт, ноль не показывают", async () => {
    reads["/products/queue"] = { codes: 38, questions: 0 };
    reads["/products/groups"] = { total: 0, copies: 0, items: [] };
    await queue("codes");
    expect(tabs()).toEqual([38, null]);
  });

  it("остаток стоит у каждого кода, а роли без остатков его нет", async () => {
    const code = (id: number, stock: string | null) => ({
      ...{ id, code: `00${id}`, is_main: id === 1, prices: 0, stock },
    });
    const group = (id: number, items: object[]) => ({
      ...{ id, name: "Ванилин", unit: "кг", chosen: false, items },
    });
    reads["/products/groups"] = {
      ...{ total: 3, copies: 3 },
      items: [
        group(1, [code(1, "0.000"), code(2, "12.500")]),
        ...[group(2, [code(3, null)]), group(4, [code(4, "0.000"), code(5, "0.000")])],
      ],
    };
    await queue("codes");
    const lines = [...document.querySelectorAll(".code")].map((row) => clean(row.textContent!));
    expect(lines[0]).toContain(t.queue.noStock);
    expect(lines[1]).toContain("остаток 12,5");
    // Роль остатков не видит. Остатка нет ни у одного кода — выбирать по нему нечего.
    for (const line of lines.slice(2)) expect(line).not.toContain("остат");
    expect(lines).toHaveLength(5);
  });

  const check = {
    sheet: { file_name: "прайс.xlsx", uploaded_at: `${PAST}T04:00:00Z`, uploaded_by: "Алия" },
    counts: { rows: 400, question: 173, auto: 200, linked: 20, absent: 7, no_price: 3 },
    rows: [
      {
        ...{ id: 4, position: 1, group: "", name: "Сахар", price: "10", price_docs: "10" },
        ...{ pack: "", status: "question", product: null, candidates: [] },
      },
    ],
  };

  it("отбор прайса несёт числа, плитки их не повторяют, решение меняет число вкладки", async () => {
    reads["/products/queue"] = { codes: 0, questions: 173 };
    reads["/products/price-check"] = check;
    await queue("price");
    const options = [...document.querySelectorAll("option")].map((item) => clean(item.text));
    expect(options).toEqual([
      ...["Все строки", "Вопросы: 173", "Связала CRM: 200", "Связал человек: 20"],
      "Нет в 1С: 7",
    ]);
    const tiles = [...document.querySelectorAll(".stat-tile span")].map((item) => item.textContent);
    expect(tiles).toEqual([t.priceCheck.counts.rows, t.priceCheck.counts.no_price]);
    expect(tabs()).toEqual([null, 173]);
    reads["/products/queue"] = { codes: 0, questions: 172 };
    await press(t.priceCheck.absent);
    await act(async () => void (await new Promise((done) => setTimeout(done, 10))));
    expect(sent).toEqual([["/products/price-check/4", { product_id: null }]]);
    expect(tabs()).toEqual([null, 172]);
  });

  // Строка уходила из вопросов без имени и без пути назад: промах искали среди 176 строк.
  it.each([
    ["вопрос", "question", null, ["/products/price-check/4/reopen", {}]],
    ["пара CRM", "auto", 7, ["/products/price-check/4/reopen", {}]],
    ["пара человека", "linked", 7, ["/products/price-check/4", { product_id: 7 }]],
    ["ответ «Нет в 1С»", "absent", null, ["/products/price-check/4", { product_id: null }]],
  ])("промах в сверке с прайсом возвращают: был %s", async (_, status, id, back) => {
    const near = { ...{ id: 8, name: "Сахар 50 кг", code: "008" }, pack: "", prices: [] };
    const product = id && { ...near, id };
    reads["/products/price-check"] = {
      ...check,
      rows: [{ ...check.rows[0], status, product, candidates: [near] }],
    };
    await queue("price");
    if (status !== "question") await press(t.priceCheck.change);
    await press(t.priceCheck.match);
    const offer = readUndo()!;
    expect(clean(offer.text)).toBe("Связано с товаром 1С: Сахар");
    asked = [];
    await act(async () => {
      await offer.back();
      offer.after();
      await new Promise((done) => setTimeout(done, 10));
    });
    expect(sent).toEqual([["/products/price-check/4", { product_id: 8 }], back]);
    expect(asked).toContain("/products/price-check"); // строка снова на экране
    expect(asked).toContain("/products/queue");
  });

  it("«Нет в 1С» называет строку", async () => {
    reads["/products/price-check"] = check;
    await queue("price");
    await press(t.priceCheck.absent);
    expect(clean(readUndo()!.text)).toBe("Нет в 1С: Сахар");
  });

  it("строку прайса ищут по названию и рубрике", async () => {
    const row = (id: number, group: string, name: string) => ({
      ...check.rows[0],
      id,
      group,
      name,
    });
    const rows = [
      row(1, "Специи", "Каркаде Нигерия"),
      row(2, "", "Сахар"),
      row(3, "Специи", "Мак"),
    ];
    reads["/products/price-check"] = { ...check, rows };
    await queue("price");
    const input = document.querySelector<HTMLInputElement>(`[aria-label="${t.priceCheck.find}"]`)!;
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    const names = async (text: string) => {
      await act(async () => {
        set.call(input, text);
        input.dispatchEvent(new Event("input", { bubbles: true }));
      });
      return [...document.querySelectorAll(".check-head b")].map((item) => item.textContent);
    };
    expect(await names("нигерия карк")).toEqual(["Каркаде Нигерия"]);
    expect(await names("СПЕЦИИ")).toEqual(["Каркаде Нигерия", "Мак"]);
    expect(await names("соль")).toEqual([]);
    expect(page()).toContain(clean(t.priceCheck.notFound));
    expect(page()).not.toContain(t.priceCheck.empty);
    expect(await names("")).toHaveLength(3);
  });

  it("новый файл прайса меняет число вкладки", async () => {
    reads["/products/queue"] = { codes: 0, questions: 1 };
    reads["/products/price-check"] = check;
    await queue("price");
    reads["/products/queue"] = { codes: 0, questions: 9 };
    const input = document.querySelector<HTMLInputElement>("input[type=file]")!;
    Object.defineProperty(input, "files", { value: [new File(["x"], "прайс.xlsx")] });
    await act(async () => {
      input.dispatchEvent(new Event("change", { bubbles: true }));
      await new Promise((done) => setTimeout(done, 30));
    });
    expect(tabs()).toEqual([null, 9]);
  });

  it("на телефоне числа прайса — 1 строка", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      ...{ matches: true, media: query },
      ...{ addEventListener: () => undefined, removeEventListener: () => undefined },
    }));
    reads["/products/price-check"] = check;
    await queue("price");
    expect(document.querySelectorAll(".stat-tile")).toHaveLength(0);
    expect(page()).toContain("Строк прайса: 400 · Без цены: 3");
  });
});

test("плитка «Сайт ждёт публикации» есть, пока ждёт черновик, и ведёт на сайт", async () => {
  const { DayTiles } = await import("./sections/RoleDay");
  const day = (site: number | null) =>
    ({ approvals: { campaigns: null, claims: null, site } }) as never;
  await show(createElement(DayTiles, { day: day(0), menu: ["site"] }));
  expect(page()).toBe("");
  await show(createElement(DayTiles, { day: day(2), menu: ["site"] }));
  expect(page()).toContain(t.roleDay.site);
  await act(async () => document.querySelector<HTMLElement>("button")!.click());
  expect(opened).toEqual([["site", "main"]]);
});

// Претензий 0, а плитка директора писала «все в сроке»: считать было нечего (T62, круг 104).
test("плитка «Претензии ждут решения»: «все в сроке» — только когда претензии есть", async () => {
  const { DayTiles } = await import("./sections/RoleDay");
  const said = async (count: number, late: number) => {
    const day = { approvals: { campaigns: null, claims: { count, late }, site: null } } as never;
    await show(createElement(DayTiles, { day, menu: ["claims"] }));
    return page();
  };
  const fine = t.roleDay.inTime.replaceAll("\u00a0", " ");
  expect((await said(0, 0)).replaceAll("\u00a0", " ")).not.toContain(fine);
  expect((await said(2, 0)).replaceAll("\u00a0", " ")).toContain(fine);
  expect((await said(2, 1)).replaceAll("\u00a0", " ")).not.toContain(fine);
});
