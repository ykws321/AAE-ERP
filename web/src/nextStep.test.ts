// @vitest-environment jsdom
// Кнопка следующего шага не теряет набранное (D-210, T62, круг 52). «Передать на проверку»
// отправляла претензию без правок формы, «Утвердить» утверждало прежний план, а не тот, что
// на экране, смена этапа стирала набранную квалификацию сделки.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { setAsker } from "./ask";
import { ApiError } from "./api";
import { afterMove, problemText } from "./hooks";
import { StartView, ViewsSlot } from "./nav";
import type { SectionViews } from "./nav";
import ActPart from "./sections/ActPart";
import { ClaimWindow } from "./sections/Claims";
import DealWindow from "./sections/DealWindow";
import Documents from "./sections/Documents";
import PlanWindow from "./sections/PlanWindow";
import FunnelSettings from "./sections/FunnelSettings";
import { SampleForm, SampleWindow } from "./sections/Samples";
import Site from "./sections/Site";
import { t } from "./strings";
import { Modal } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-01T08:05:00Z";
const claim = {
  ...{ id: 4, status: "accepted", client: { id: 3, name: "Проба" }, deal_id: 5, owner: "Проба" },
  ...{ order_id: 7, order_open: true, product: { id: 9, name: "Глазурь" }, batch: "11/03" },
  ...{ problem: "недовес", photos: [], check_note: "", checked_at: null, decision: "", source: "" },
  ...{ decision_note: "", decided_at: null, execution_note: "", executed_at: null },
  ...{ created_at: AT, due_at: AT, late: false },
};
const deal = {
  ...{ id: 5, client: "Проба", client_id: 3, funnel: "new_client", stage: "first", owner: "" },
  next_stages: ["second"],
  needs_terms: "",
  closed_chat: null,
  missing: [],
  ...{ result: "open", due_at: AT, facts: { volume: "10", supplier: "Прежний" }, events: [] },
  tasks: [{ id: 8, title: "Позвонить", due_at: AT, done_at: null, state: "open" }],
};
const meta = {
  funnels: [
    { code: "new_client", stages: ["first", "second"].map((code) => ({ code, minutes: 60 })) },
  ],
  ...{ system_funnels: [], facts: ["volume", "supplier"], reasons: [], sources: [], people: [] },
};
const line = { owner_id: 2, group: "", metric: "shipped_sum", target: "500.00" };
const plan = {
  ...{ month: "2026-12-01", status: "approval", can_edit: true, can_approve: true, lines: [line] },
  ...{ people: [{ id: 2, name: "Проба" }], groups: [], before: [], updated_by: "", updated_at: AT },
  ...{ approved_by: "", approved_at: AT },
};
const sample = {
  ...{ id: 6, status: "issued", client: { id: 3, name: "Проба" }, deal_id: 5, owner: "", note: "" },
  ...{ tech_note: "прежняя", result: "", result_note: "", created_at: AT, issued_at: AT },
  ...{ done_at: null, lines: [] },
};
const file = {
  ...{ id: 2, title: "Прайс", kind: "price", note: "", valid_until: null, expired: false },
  ...{ products: [], name: "a.pdf", mime: "application/pdf", size: 10, sent: 0, archived: true },
  ...{ created_at: AT, text_state: "ok", text_chars: 1 },
};
const site = {
  ...{ url: "https://a.kz", key_set: true, price_type_id: null, price_types: [], problems: [] },
  draft: {
    ...{ layout: "palette", contacts: { phone: "+7 727 000 00 00" }, company: {}, texts: {} },
    ...{ cats: [], products: [] },
  },
  ...{ unpublished: [] as string[], draft_at: null, draft_by: "", draft_by_agent: false },
  ...{ version: null, versions: [{ id: 1, number: 1, at: AT, by: "", note: "" }], pushed_at: null },
  ...{ push_error: "", leads_at: null, leads_error: "", can_publish: true, can_settings: true },
  ...{ photos: [], schema: { layouts: ["palette", "task"], contacts: [], company: [], texts: [] } },
};
const net = vi.hoisted(() => ({
  posts: [] as [string, unknown][],
  reads: {} as Record<string, unknown>,
  answer: (path: string): unknown => path,
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    const place = path.replace("/api/v1", "");
    return place in net.reads ? Promise.resolve(net.reads[place]) : new Promise(() => undefined);
  },
  postJson: (path: string, body: unknown) => {
    const place = path.replace("/api/v1", "");
    net.posts.push([place, body]);
    const answer = net.answer(place);
    return answer instanceof Error ? Promise.reject(answer) : Promise.resolve(answer);
  },
  upload: () => Promise.resolve({ ...claim, status: "check", photos: [{ id: 1, name: "a.png" }] }),
}));

let root: Root;
beforeEach(() => {
  net.posts = [];
  net.reads = { "/claims/4": claim, "/deals/5": deal, "/deals/meta": meta, "/site": site };
  net.reads["/plans/2026-12-01"] = plan;
  net.reads["/samples/6"] = sample;
  net.reads["/library"] = { total: 1, items: [file] };
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  setAsker(async () => true);
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const me = {
  menu: ["samples"],
  actions: [
    ...["claims.create", "claims.check", "samples.request", "samples.tech", "samples.result"],
    "library.edit",
  ],
};
let views: SectionViews | null = null;
const keepViews = (next: SectionViews | null) => void (views = next);
const show = <P extends object>(what: ComponentType<P>, props: object, view = "") => {
  const section = createElement(what, { me, ...props } as never);
  const start = createElement(StartView, { value: view }, section);
  return act(async () => root.render(createElement(ViewsSlot, { value: keepViews }, start)));
};
type Box = HTMLInputElement | HTMLTextAreaElement;
const fields = () => [...document.querySelectorAll<Box>("textarea, input:not([type=search])")];
const holding = (value: string) => fields().find((field) => field.value === value)!;
const put = (box: Box, value: string) =>
  act(async () => {
    const kind = box instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(kind.prototype, "value")!.set!.call(box, value);
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
const press = (text: string) =>
  act(async () =>
    [...document.querySelectorAll<HTMLElement>("button")]
      .find((button) => button.textContent!.trim() === text)!
      .click(),
  );
const places = () => net.posts.map(([place]) => place);

test("претензия: «Передать на проверку» сначала пишет правки формы", async () => {
  net.answer = () => claim;
  await show(ClaimWindow, { claimId: 4, onClose: () => undefined });
  await put(holding("недовес"), "недовес 2 кг");
  await press(t.claims.toCheck);
  expect(places()).toEqual(["/claims/4", "/claims/4/to-check"]);
  expect(net.posts[0][1]).toEqual({ problem: "недовес 2 кг" }); // только правка (D-236)
});

test("претензия без правок уходит 1 запросом, «Сохранить» только пишет", async () => {
  net.answer = () => claim;
  await show(ClaimWindow, { claimId: 4, onClose: () => undefined });
  await press(t.claims.toCheck);
  expect(places()).toEqual(["/claims/4/to-check"]);
  net.posts = [];
  await press(t.claims.save);
  expect(net.posts).toEqual([["/claims/4", {}]]);
});

// Правка руками: курсор вошёл в поле, затем текст. Крестик спрашивает о незаписанном.
const typed = async (value: string, next: string) => {
  const box = holding(value);
  await act(async () => box.focus());
  await put(box, next);
};
const cross = async () => {
  const ask = vi.fn(async () => false);
  setAsker(ask);
  await act(async () =>
    document.querySelector<HTMLElement>("dialog .modal-head button:last-of-type")!.click(),
  );
  return ask.mock.calls.length;
};

test("претензия: отказ шага оставляет записанные правки, окно закрывается без вопроса", async () => {
  const closed = vi.fn();
  net.answer = (place) => (place.endsWith("/to-check") ? new Error("нет") : claim);
  await show(ClaimWindow, { claimId: 4, onClose: closed });
  await typed("недовес", "недовес 2 кг");
  await press(t.claims.toCheck);
  expect([places().length, Boolean(holding("недовес 2 кг"))]).toEqual([2, true]);
  expect(await cross()).toBe(0);
  expect(closed).toHaveBeenCalledWith(true);
});

test("«Сохранить» в претензии: крестик больше не спрашивает, без записи — спрашивает", async () => {
  net.answer = () => claim;
  await show(ClaimWindow, { claimId: 4, onClose: () => undefined });
  await typed("недовес", "недовес 2 кг");
  expect(await cross()).toBe(1);
  await press(t.claims.save);
  expect(await cross()).toBe(0);
});

test("заметка технолога записана, а отзыв набран: крестик спрашивает об отзыве", async () => {
  net.answer = () => ({ ...sample, tech_note: "новая заметка" });
  await show(SampleWindow, { sampleId: 6, onClose: () => undefined });
  await typed("прежняя", "новая заметка");
  await typed("", "клиенту понравилось");
  await press(t.samples.saveTech);
  expect(await cross()).toBe(1);
  await put(holding("клиенту понравилось"), "");
  expect(await cross()).toBe(0);
});

test("квалификация записана, а задача набрана: крестик спрашивает о задаче", async () => {
  net.answer = () => ({ ...deal, facts: { volume: "25 т", supplier: "" } });
  await show(DealWindow, { dealId: 5, onClose: () => undefined });
  await typed("10", "25 т");
  await typed("", "Позвонить завтра");
  await press(t.deals.saveFacts);
  expect(await cross()).toBe(1);
  await put(holding("Позвонить завтра"), "");
  expect(await cross()).toBe(0);
});

test("акт сверки запрошен: период больше не держит окно", async () => {
  const card = (props: { onClose: () => void }) => {
    const box = { title: "Проба", onClose: props.onClose } as never;
    return createElement(Modal, box, createElement(ActPart, { clientId: 3 }));
  };
  net.reads["/clients/3/acts"] = [];
  net.answer = () => ({ id: 1, status: "ready", start: "2026-01-01", end: "2026-12-01" });
  await show(card, { onClose: () => undefined });
  const start = fields()[0].value;
  await typed(start, "2026-02-01");
  expect(await cross()).toBe(1);
  await press(t.clients.acts.ask);
  expect(await cross()).toBe(0);
});

test("претензия: фото не стирает набранный итог проверки, а «Проверено» — стирает", async () => {
  net.reads["/claims/4"] = { ...claim, status: "check" };
  net.answer = () => ({ ...claim, status: "check" });
  await show(ClaimWindow, { claimId: 4, onClose: () => undefined });
  await put(
    fields().find((field) => field.tagName === "TEXTAREA")!,
    "партия цела",
  );
  const file = document.querySelector<HTMLInputElement>("input[type=file]")!;
  Object.defineProperty(file, "files", { value: [new File(["x"], "a.png")] });
  await act(async () => file.dispatchEvent(new Event("change", { bubbles: true })));
  expect(document.querySelectorAll(".claim-photos img").length).toBe(1);
  expect(Boolean(holding("партия цела"))).toBe(true);
  await press(t.claims.checked);
  expect([places(), holding("партия цела")]).toEqual([["/claims/4/checked"], undefined]);
});

test("сделка: этап и задача не стирают набранную квалификацию", async () => {
  net.answer = () => ({ ...deal, stage: "second", facts: { volume: "10", supplier: "С сервера" } });
  net.reads["/deals/5"] = deal;
  await show(DealWindow, { dealId: 5, onClose: () => undefined });
  await put(holding("10"), "25 т");
  await act(async () => document.querySelectorAll<HTMLElement>(".stage-step")[1].click());
  expect(places()).toEqual(["/deals/5/stage"]);
  // Правка на месте, а поле без правки взяло значение сервера.
  expect([Boolean(holding("25 т")), Boolean(holding("С сервера"))]).toEqual([true, true]);
  net.reads["/deals/5"] = { ...deal, facts: { volume: "10", supplier: "С сервера" } };
  await press(t.deals.done);
  expect(Boolean(holding("25 т"))).toBe(true);
  // Своя кнопка записала: в поле то, что ответил сервер.
  net.answer = () => ({ ...deal, facts: { volume: "25", supplier: "" } });
  await press(t.deals.saveFacts);
  expect(Boolean(holding("25"))).toBe(true);
});

test("план: «Утвердить» утверждает то, что на экране", async () => {
  net.answer = () => plan;
  await show(PlanWindow, { month: "2026-12-01", today: "2026-12-24", onClose: () => undefined });
  await press(t.plans.approve);
  expect(places()).toEqual(["/plans/2026-12-01/approve"]);
  net.posts = [];
  await put(fields()[0], "700");
  await press(t.plans.approve);
  expect(places()).toEqual(["/plans/2026-12-01", "/plans/2026-12-01/approve"]);
  expect(net.posts[0][1]).toEqual({ lines: [{ ...line, target: "700" }] });
});

test("образцы: отзыв не стирает набранную заметку технолога", async () => {
  net.answer = () => ({ ...sample, status: "done", result: "liked" });
  await show(SampleWindow, { sampleId: 6, onClose: () => undefined });
  await put(holding("прежняя"), "новая заметка");
  await act(async () => document.querySelector<HTMLElement>("input[type=radio]")!.click());
  await press(t.samples.saveResult);
  expect(places()).toEqual(["/samples/6/answer"]);
  expect(Boolean(holding("новая заметка"))).toBe(true);
  net.answer = () => ({ ...sample, tech_note: "с сервера" });
  await press(t.samples.saveTech);
  expect(Boolean(holding("с сервера"))).toBe(true);
});

test("документ: «Из архива» пишет и правки карточки, без правок — только архив", async () => {
  const open = async () => {
    await show(Documents, {}, "archive");
    await act(async () => document.querySelector<HTMLElement>(".file-row")!.click());
  };
  net.answer = () => ({});
  await open();
  await put(holding("Прайс"), "Прайс декабрь");
  await press(t.library.fromArchive);
  expect(places()).toEqual(["/library/2", "/library/2/archive"]);
  await act(async () => root.render(null));
  net.posts = [];
  await open();
  await press(t.library.fromArchive);
  expect(places()).toEqual(["/library/2/archive"]);
});

test("сайт: настройки не стирают правки черновика", async () => {
  net.answer = () => site;
  await show(Site, {}, "main");
  await act(async () => document.querySelectorAll<HTMLElement>(".site-layout")[1].click());
  await act(async () => views!.pick("settings"));
  expect(document.body.textContent).toContain(t.site.dirty);
  await press(t.site.saveSettings);
  expect(places()).toEqual(["/site/settings"]);
  expect(document.body.textContent).toContain(t.site.dirty);
});

test("сайт: версия вместо черновика с правками спрашивает, без правок — нет", async () => {
  const ask = vi.fn(async () => false);
  setAsker(ask);
  net.answer = () => site;
  await show(Site, {}, "versions");
  await press(t.site.restore);
  expect([ask.mock.calls.length, places()]).toEqual([0, ["/site/versions/1/restore"]]);
  await act(async () => root.render(null));
  net.posts = [];
  net.reads["/site"] = { ...site, unpublished: ["texts"] };
  await show(Site, {}, "versions");
  await press(t.site.restore);
  expect([ask.mock.calls.length, places()]).toEqual([1, []]);
});

// Цена в 1С выросла, а на сайте стоит цена дня публикации: CRM об этом молчала (круг 81).
test("сайт: старые цены названы, 3 товара по имени, остальные числом", async () => {
  net.reads["/site"] = site;
  await show(Site, {});
  expect(document.querySelector(".site-warn")).toBeNull();
  await act(async () => root.render(null));
  const move = (id: number) => ({ name: `Мак ${id}`, site: 1390, now: id === 2 ? null : 1500 });
  net.reads["/site"] = { ...site, prices_moved: [1, 2, 3, 4, 5].map(move) };
  await show(Site, {});
  const text = document.querySelector(".site-status")!.textContent!.replace(/\s/g, " ");
  expect(document.querySelector(".site-warn")!.textContent).toBe(t.site.pricesMoved(5));
  expect(text).toContain("«Мак 1»: на сайте 1 390 ₸, теперь 1 500 ₸; «Мак 2»");
  expect(text).toContain("«Мак 3»");
  expect(text).not.toContain("«Мак 4»");
  expect(text).toContain("; ещё товаров: 2.");
  await act(async () => root.render(null));
  net.reads["/site"] = { ...site, prices_moved: [1, 2, 3].map(move) };
  await show(Site, {});
  expect(document.querySelector(".site-status")!.textContent).not.toContain("ещё товаров");
});

// «0,5 кг» образца — обычный ввод, а сервер понимает только точку: заявка не уходила.
test("заявка на образцы понимает «0,5» и «1 000»", async () => {
  net.reads["/products/pick"] = [{ id: 9, code: "9", name: "Проба", unit: "кг" }];
  await show(SampleForm, { dealId: 5, onClose: () => undefined });
  const find = document.querySelector<HTMLInputElement>("input[type=search]")!;
  await put(find, "проба");
  await vi.waitFor(() => expect(document.querySelector(".product-picks button")).not.toBeNull());
  await act(async () => document.querySelector<HTMLElement>(".product-picks button")!.click());
  const lines = () => (net.posts.at(-1)?.[1] as { lines: unknown } | undefined)?.lines;
  await put(holding("1"), "0,5");
  await press(t.samples.send);
  expect(lines()).toEqual([{ product_id: 9, quantity: "0.5" }]);
  await put(holding("0,5"), "1 000");
  await press(t.samples.send);
  expect(lines()).toEqual([{ product_id: 9, quantity: "1000" }]);
});

test("срок этапа «1,5 дня» — 1,5 дня, а не 15", async () => {
  net.reads["/deals/settings"] = {
    stages: [{ funnel: "new_client", stage: "lead", minutes: 1440, default: 1440 }],
    ...{ rhythm: { factor: "1.5", days: 30 }, rhythm_default: { factor: "1.5", days: 30 } },
    can_edit: true,
  };
  net.answer = () => net.reads["/deals/settings"];
  await show(FunnelSettings, { onClose: () => undefined });
  await put(holding("1"), "1,5,2 дня");
  await put(holding("30"), "1 000");
  await press(t.save);
  expect(net.posts.at(-1)).toEqual([
    "/deals/settings",
    {
      stages: [{ funnel: "new_client", stage: "lead", minutes: 2189 }],
      rhythm: { days: 1000 }, // соседнее поле не тронуто и не уходит (D-236)
    },
  ]);
  net.answer = (path) => path;
});

// Шаг уже сделан под открытым окном (T62, круг 55): второй человек видел отказ «закройте окно и
// откройте снова», а кнопка стояла на месте.
const button = (text: string) =>
  [...document.querySelectorAll("button")].some((row) => row.textContent!.trim() === text);
const gone = (code: string) => () => new ApiError(409, code);

test("претензию уже передали: окно показывает новый этап само", async () => {
  const closed = vi.fn();
  net.answer = gone("claim_stage");
  await show(ClaimWindow, { claimId: 4, onClose: closed });
  net.reads["/claims/4"] = { ...claim, status: "execution", check_note: "Партия влажная" };
  await press(t.claims.toCheck);
  expect(document.body.textContent).toContain(t.stepGone);
  expect(document.body.textContent).toContain("Партия влажная");
  expect(button(t.claims.toCheck)).toBe(false);
  await cross();
  expect(closed).toHaveBeenCalledWith(true); // список под окном тоже перечитается
});

test("в окне есть набранное: оно остаётся, отказ стоит у кнопки", async () => {
  net.answer = gone("claim_stage");
  await show(ClaimWindow, { claimId: 4, onClose: () => undefined });
  net.reads["/claims/4"] = { ...claim, status: "check" };
  await typed("недовес", "недовес 2 кг");
  await press(t.claims.toCheck);
  expect(document.body.textContent).toContain(t.errors.claim_stage);
  expect(Boolean(holding("недовес 2 кг"))).toBe(true);
});

test("заявку на образцы уже отменили: окно показывает это само", async () => {
  net.reads["/samples/6"] = { ...sample, status: "requested" };
  net.answer = gone("sample_status");
  await show(SampleWindow, { sampleId: 6, onClose: () => undefined });
  net.reads["/samples/6"] = { ...sample, status: "cancelled" };
  await press(t.samples.cancel);
  expect(document.body.textContent).toContain(t.stepGone);
  expect(document.body.textContent).toContain(t.samples.status.cancelled);
  expect(button(t.samples.cancel)).toBe(false);
});

test("сделку уже закрыли: окно показывает итог, слова стоят у этапов", async () => {
  net.answer = gone("deal_closed");
  await show(DealWindow, { dealId: 5, onClose: () => undefined });
  net.reads["/deals/5"] = { ...deal, result: "won", tasks: [] };
  await press(t.deals.done);
  expect(document.body.textContent).toContain(t.stepGone);
  expect(document.body.textContent).toContain(t.deals.resultWon);
});

test("afterMove: перечитывает только после отказа «шаг уже сделан»", async () => {
  const read = vi.fn(() => Promise.resolve("свежее"));
  expect(await afterMove(new ApiError(409, "bad_stage"), read)).toBe("свежее");
  expect(await afterMove(new ApiError(422, "bad_stage"), read)).toBeNull();
  expect(await afterMove(new ApiError(409, "phone_taken"), read)).toBeNull();
  expect(await afterMove(new Error("нет"), read)).toBeNull();
  expect(read).toHaveBeenCalledTimes(1);
  // Прочитать не вышло: прежний отказ остаётся.
  const fails = () => Promise.reject(new ApiError(403, "forbidden"));
  expect(await afterMove(new ApiError(409, "bad_stage"), fails)).toBeNull();
  expect(problemText(new ApiError(409, "bad_stage"))).toBe(t.errors.order_stage);
  expect(problemText(new ApiError(422, "bad_stage"))).toBe(t.errors.bad_stage);
});
