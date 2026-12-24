// @vitest-environment jsdom
// Круг 84 (T62): CRM знает, кто решил, когда и почему, — экран это говорит.
import { act, createElement } from "react";
import type { ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { DOT, formatMoment, momentFact } from "./format";
import { StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-01T08:05:00Z";
const LATER = "2026-12-03T09:10:00Z";
let root: Root;
let reads: Record<string, unknown>;

beforeEach(() => {
  reads = {};
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.stubGlobal("fetch", async (path: string) => {
    const answer = reads[path.replace("/api/v1", "").split("?")[0]] ?? [];
    return new Response(JSON.stringify(answer), {
      headers: { "content-type": "application/json" },
    });
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

async function show(screen: ReactNode, view = "") {
  await act(async () => root.render(createElement(StartView, { value: view }, screen)));
  await act(async () => new Promise((done) => setTimeout(done, 30)));
}
const cards = (place: string) =>
  [...document.querySelectorAll(place)].map((card) => card.textContent ?? "");

test("претензия называет день исполнения между решением и ответом клиенту", async () => {
  const { ClaimWindow } = await import("./sections/Claims");
  reads["/claims/4"] = {
    ...{ id: 4, status: "closed", client: { id: 3, name: "Проба" }, deal_id: 5, owner: "Дана" },
    ...{ order_id: null, order_open: false, product: null, batch: "", problem: "П", photos: [] },
    ...{ check_note: "", checked_at: null, decision: "refuse", source: "none", decision_note: "" },
    ...{ decided_at: AT, execution_note: "Акт 5", executed_at: LATER, told_at: LATER, to_tell: "" },
    ...{ created_at: AT, due_at: AT, late: false },
  };
  const me = { id: 1, actions: [], menu: [], role: "manager" } as unknown as Me;
  await show(createElement(ClaimWindow, { me, claimId: 4, onClose: () => undefined }));
  const c = t.claims;
  expect(document.querySelector("p.muted.num")!.textContent).toContain(
    [momentFact(c.decided, AT), momentFact(c.done, LATER), momentFact(c.told, LATER)].join(DOT),
  );
});

test("сетка бонусов называет того, кто ввёл её в работу", async () => {
  const { default: BonusGrids } = await import("./sections/BonusGrids");
  const grid = {
    ...{ id: 1, name: "Сетка", status: "active", since: "2026-12-01", until: null, rules: [] },
    ...{ updated_by: "РОП", updated_at: AT, activated_by: "Ерлан Директор", activated_at: AT },
  };
  const draft = { ...grid, id: 2, status: "draft", since: null, activated_by: "" };
  reads["/plans/grids"] = { grids: [grid, draft], people: [], can_edit: true, can_activate: true };
  await show(createElement(BonusGrids, { today: "2026-12-24", onClose: () => undefined }));
  const [first, second] = cards("li p");
  expect(first).toContain(t.bonus.startedBy("Ерлан Директор"));
  expect(second).not.toContain(t.bonus.startedBy(""));
});

test("автосообщение говорит, когда ушло последнее", async () => {
  const { default: Campaigns } = await import("./sections/Campaigns");
  const row = (kind: string, last_sent_at: string | null) => ({
    ...{ kind, enabled: true, text: "Т", channel_id: null, channel: "", ads: false, fields: [] },
    ...{ sent: 3, lost: 0, skipped: 0, drafts: null, updated_by: "", updated_at: null },
    last_sent_at,
  });
  reads["/campaigns/setup"] = { channels: [], actions: [], segments: [], industries: [] };
  reads["/campaigns/auto"] = {
    ...{ items: [row("order_packed", LATER), row("order_shipped", null)], days: 30 },
  };
  const me = { id: 1, actions: ["campaigns.write"], menu: [], role: "marketer" } as unknown as Me;
  await show(createElement(Campaigns as React.FunctionComponent<{ me: Me }>, { me }), "auto");
  const [first, second] = cards("button small.num");
  expect(first).toContain(momentFact(t.campaigns.autoLast, LATER));
  expect(second).not.toContain(t.campaigns.autoLast);
});

test("урок агента называет того, кто его включил или выключил", async () => {
  const { default: Agent } = await import("./sections/Agent");
  const lesson = (id: number, state: string, switched_by: string) => ({
    ...{ id, source: "review", skill: "", situation: "", answer: "", review: "", comment: "" },
    ...{ text: "Урок", state, topic: "", author: "", edited: false, created_at: AT },
    ...{ switched_by, switched_at: switched_by ? LATER : null },
  });
  reads["/agent/learning"] = { studies: [], examples: {}, lessons: {}, can_edit: true };
  reads["/agent/lessons"] = {
    items: [
      lesson(1, "on", "Дана"),
      lesson(2, "off", "Дана"),
      lesson(3, "on", ""),
      lesson(4, "held", "Дана"),
    ],
    total: 4,
  };
  const me = { id: 1, actions: [], menu: [], role: "sales_head" } as unknown as Me;
  await show(createElement(Agent as React.FunctionComponent<{ me: Me }>, { me }), "learning");
  const { on, off } = t.learning.switched;
  const heads = cards(".agent-run header");
  expect(heads).toHaveLength(4);
  expect(heads[0]).toContain(on("Дана", formatMoment(LATER)));
  expect(heads[1]).toContain(off("Дана", formatMoment(LATER)));
  // Включила сама CRM, а «ждёт владельца» — ещё не решение.
  for (const head of heads.slice(2)) expect(head).not.toContain("Кто в");
});
