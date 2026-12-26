// @vitest-environment jsdom
// Шаги, которым вопрос передаёт переменная (D-250): «нет» ничего не шлёт, «да» шлёт. Остальные
// вопросы держат ask.test.ts (задан каждый) и undo.test.ts.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { setAsker } from "./ask";
import type { Question } from "./ask";
import type { Me } from "./api";
import { StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-01T10:00:00Z";
const launch = {
  ...{ id: 1, name: "Запуск", skill: "answer", skills: [], probe: null, function: "answer" },
  ...{ circle: "all", channel_ids: [], channels: [], hours: "", max_messages: null, volume: null },
  ...{ daily_dialogs: 5, intro: "", model: "", effort: "", stop_on_complaint: false, state: "on" },
  ...{ reason: "", created_by: "", started_at: AT, updated_at: AT },
  stats: {
    ...{ dialogs: 0, dialogs_today: 0, answers: 0, handoffs: 0, drafts_used: 0, drafts_clean: 0 },
    ...{ requests: 0, cost: null },
  },
};
const run = (id: number, probe: object | null) => ({
  ...{ id, skill: "Ответ", probe, function: "answer", status: "draft", reason: "", dialog_id: 1 },
  ...{ who: "Клиент", client_text: "Есть мак?", text: "Есть.", note: "", human_text: "" },
  ...{ review: "", review_note: "", reviewed_by: "", delivery: "", lesson_state: "" },
  ...{ lesson_text: "", files: [], created_at: AT },
});
const version = {
  ...{ id: 4, number: 2, text: "Текст", note: "", author: "", created_at: AT },
  ...{ active: false, was_active: true, probe: null },
};
const skill = {
  ...{ id: 3, code: "answer", title: "Ответ", part: "task", active: 1, versions: 2, tasks: [] },
  history: [version],
};
const number = (id: number, kind: string, paused = false) => ({
  ...{ id, kind, title: `Номер ${id}`, phone: "", state: "working", mode: "off", paused },
  ...{ lead_rule: "owner", owner_id: null, members: [], dialogs: 0, pause_reason: "" },
  ...{ link_error: "", label: 1, history_progress: null, history_done_at: null },
  ...{ first_today: 0, first_week: 0, mailing_new_limit: 5, mailing_known_limit: 5 },
});
const campaign = {
  ...{ id: 3, name: "Проба", segment: "all", city: "", product: "", product_id: null, group: "" },
  ...{ group_without: "", channel_id: 1, channel: "Номер", text: "Текст", text_b: "" },
  ...{ subject: "", channel_kind: "whatsapp", status: "draft", held: false, size: 120 },
  ...{ control_size: 0, sent: 0, created_by: "", created_at: AT, approved_by: "" },
  ...{ started_at: null, finished_at: null, actions: ["launch", "stop"], updated_at: AT },
};
const reads: Record<string, unknown> = {
  "/agent/state": { stopped: false, can_stop: true, can_review: true, learn: 0, draft: 1, auto: 0 },
  "/agent/launches": {
    ...{ items: [launch], readiness: [], cross: [], channels: [], own: [], can_edit: true },
  },
  "/agent/runs": {
    ...{ total: 2 },
    items: [
      run(1, null),
      { ...run(2, { title: "Ответ", number: 2 }), client_text: "", client_kind: "voice" },
    ],
  },
  "/agent/skills": { items: [skill], tasks: [], can_edit: true, can_activate: true },
  "/agent/skills/3": skill,
  "/campaigns/setup": { segments: ["all"], channels: [], groups: [], stop_line: "" },
  "/campaigns": { items: [campaign], counts: { draft: 1 } },
  "/campaigns/3": campaign,
};
let posts: string[] = [];
let recipients = 87;
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  postJson: (path: string) => {
    posts.push(path.replace("/api/v1", ""));
    // Подсчёт получателей — чтение: его число стоит в вопросе.
    if (path.endsWith("/preview")) return Promise.resolve({ recipients });
    return Promise.reject(new Error("нет связи"));
  },
  getJson: (path: string) =>
    Promise.resolve(reads[path.replace("/api/v1", "").split("?")[0]] ?? []),
}));

let root: Root;
let asked: Question[] = [];
let agrees = false;
beforeEach(() => {
  [posts, asked] = [[], []];
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  setAsker(async (question) => {
    asked.push(question);
    return agrees;
  });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const me = { menu: ["agent", "chat"], actions: ["chat.numbers", "chat.resume"] } as unknown as Me;
const show = (screen: unknown, props: object, view = "") =>
  act(async () =>
    root.render(
      createElement(
        StartView,
        { value: view || null },
        createElement(screen as ComponentType<object>, props),
      ),
    ),
  );
const button = (name: string, at = 0) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].filter(
    (item) => item.textContent === name,
  )[at];
async function asks(name: string, question: Question, path: string, at = 0) {
  [posts, asked] = [[], []];
  for (agrees of [false, true]) {
    expect(button(name, at), name).toBeDefined();
    await act(async () => button(name, at).click());
    expect(posts.includes(path), `${name}: ${agrees}`).toBe(agrees);
  }
  expect(asked).toEqual([question, question]);
}

test("агент: «Выключить» запуск и «Критичная ошибка» спрашивают", async () => {
  const { default: Agent } = await import("./sections/Agent");
  await show(Agent, { me }, "launches");
  await asks(t.agentPage.turnOff, t.agentPage.turnOffAsk, "/agent/launches/1/state");
  await act(async () => root.render(null));
  await show(Agent, { me }, "journal");
  // Круг 120: у голосового и фото текста нет — стоит вид сообщения, а не пустая строка.
  const said = [...document.querySelectorAll(".agent-run dd:first-of-type")];
  expect(said.map((item) => item.textContent)).toEqual(["Есть мак?", t.messageKinds.voice]);
  const { critical, differs } = t.agentReviews;
  await asks(critical, t.agentPage.criticalAsk, "/agent/runs/1/review");
  await asks(critical, t.agentPage.criticalProbeAsk, "/agent/runs/2/review", 1);
  [posts, asked] = [[], []];
  await act(async () => button(differs).click());
  expect([posts, asked]).toEqual([["/agent/runs/1/review"], []]);
});

test("скилл: «Сделать рабочей» спрашивает", async () => {
  const { default: AgentSkills } = await import("./sections/AgentSkills");
  await show(AgentSkills, {});
  await act(async () => document.querySelector<HTMLElement>("li button")!.click());
  const { activate, activateAsk } = t.agentPage;
  await asks(activate, activateAsk, "/agent/skills/versions/4/activate");
});

test("номера: отключение называет, что отключают; снятие паузы спрашивает", async () => {
  const { default: Numbers } = await import("./sections/Numbers");
  const items = [number(1, "whatsapp"), number(2, "email"), number(3, "instagram")];
  const data = { people: [], rules: [], items: [...items, number(4, "whatsapp", true)] };
  await show(Numbers, { me, data, onChange: () => undefined });
  const { logoutAsk, mailLogoutAsk, instagramLogoutAsk, pauseLift, pauseLiftAsk } = t.chat;
  await asks(t.chat.logout, logoutAsk, "/chat/channels/1/logout");
  await asks(t.chat.mailLogout, mailLogoutAsk, "/chat/channels/2/logout");
  await asks(t.chat.instagramLogout, instagramLogoutAsk, "/chat/channels/3/logout");
  await asks(pauseLift, pauseLiftAsk, "/chat/channels/4/pause");
});

// Круг 120: запуск «Работает», а ключа нет или кончился лимит. Раздел молчал.
test("агент: шапка говорит, почему работающие запуски молчат", async () => {
  const { default: Agent } = await import("./sections/Agent");
  const usual = reads["/agent/state"] as object;
  const line = async (more: object) => {
    reads["/agent/state"] = { ...usual, ...more };
    await act(async () => root.render(null));
    await show(Agent, { me }, "launches");
    return document.querySelector(".alert-line")?.textContent ?? "";
  };
  for (const blocked of ["agent_limit", "ai_key_missing"])
    expect(await line({ blocked })).toBe(`${t.agentPage.silent} ${t.errors[blocked]}`);
  expect(await line({ blocked: "" })).toBe("");
  // Запусков нет или агент остановлен: причина ни при чём.
  expect(await line({ blocked: "agent_limit", draft: 0 })).toBe("");
  const stopped = { stopped: true, stopped_at: AT, stopped_by: "" };
  expect(await line({ blocked: "agent_limit", ...stopped })).not.toContain(t.agentPage.silent);
  reads["/agent/state"] = usual;
});

test("кампания: «Запустить» называет свежее число получателей, «Убрать черновик» спрашивает", async () => {
  const { default: Campaigns } = await import("./sections/Campaigns");
  await show(Campaigns, {}, "draft");
  await act(async () => document.querySelector<HTMLElement>(".campaign-card")!.click());
  const { launch: go, launchAsk, drop, dropAsk } = t.campaigns;
  await asks(go, launchAsk(87), "/campaigns/3/launch");
  // Некому отправлять: CRM говорит это сразу, а не спрашивает и отказывает после «да».
  [posts, asked, recipients] = [[], [], 0];
  await act(async () => button(go).click());
  expect([asked, posts.filter((path) => path.endsWith("/launch"))]).toEqual([[], []]);
  expect(document.querySelector("dialog .error")!.textContent).toContain(t.errors.no_recipients);
  // «Убрать черновик» стоит в меню редких действий: меню открывается перед каждым нажатием.
  [posts, asked] = [[], []];
  for (agrees of [false, true]) {
    if (!button(drop))
      await act(async () =>
        document.querySelector<HTMLElement>("dialog [aria-haspopup=true]")!.click(),
      );
    await act(async () => button(drop).click());
    expect(posts.includes("/campaigns/3/stop")).toBe(agrees);
  }
  expect(asked).toEqual([dropAsk, dropAsk]);
});
