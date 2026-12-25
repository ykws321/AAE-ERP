// @vitest-environment jsdom
// Шаг, которым распоряжается браузер, может не случиться (T62, круг 71): копирование запрещено,
// голосовое не дошло. «Ключ скопирован» стояло и тогда, а ключ 1С показан 1 раз.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import css from "./sections.css?raw";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const draft = {
  ...{ id: 4, status: "ready", reason: "", instruction: "", message_id: 9 },
  ...{ text: "Есть, 500 ₸ за кг", note: "", files: [] },
  ...{ created_at: "2026-12-01T10:00:00Z" },
};
const net = vi.hoisted(() => ({ refuse: "" }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  postJson: async () => {
    const { ApiError } = await import("./api");
    if (net.refuse) throw new ApiError(403, net.refuse);
    return { name: "ПК", key: "проба-ключа" };
  },
  getJson: (path: string) =>
    Promise.resolve(
      path.endsWith("/draft") ? { draft } : { tokens: [], runs: [], warehouses: [], bases: [] },
    ),
}));

let root: Root;
let allowed = false;
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  // Браузер без права на буфер: запасной путь copyText отвечает execCommand.
  document.execCommand = () => allowed;
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  Element.prototype.scrollIntoView = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

const button = (name: string) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].filter(
    (item) => (item.textContent || item.getAttribute("aria-label")) === name,
  );
const press = (name: string) => act(async () => button(name).at(-1)!.click());
const errors = () =>
  [...document.querySelectorAll("[role=alert]")].map((el) => el.textContent!.trim());

test("черновик ответа: отказ в копировании виден, удача его убирает", async () => {
  const { default: DraftPanel } = await import("./sections/DraftPanel");
  const none = () => undefined;
  const props = { dialogId: 1, waitingId: 9, canSend: true, onUse: none, onAttach: none };
  await act(async () => root.render(createElement(DraftPanel, props)));
  allowed = false;
  await press(t.agent.copy);
  expect(errors()).toEqual([t.chat.copyFailed]);
  expect(button(t.agent.copied)).toHaveLength(0);
  allowed = true;
  await press(t.agent.copy);
  expect(errors()).toEqual([]);
  expect(button(t.agent.copied)).toHaveLength(1);
});

// Директор смотрит экран менеджера: черновика нет, экран просил его сам и писал отказ (круг 105).
test("помощник агента при просмотре чужого экрана молчит, а свой отказ называет", async () => {
  const { default: DraftPanel } = await import("./sections/DraftPanel");
  const none = () => undefined;
  const props = { dialogId: 1, waitingId: 10, canSend: true, onUse: none, onAttach: none };
  net.refuse = "view_only";
  await act(async () => root.render(createElement(DraftPanel, props)));
  expect(document.querySelector(".draft")).toBeNull();
  net.refuse = "forbidden";
  await act(async () => root.render(createElement(DraftPanel, { ...props, waitingId: 11 })));
  expect(errors()[0]).toContain(t.errors.forbidden);
  net.refuse = "";
});

// На телефоне полоса резала «Вы смотрите как Проба Менед…»: чей экран, не видно (круг 105).
test("полоса просмотра начинается с имени сотрудника", async () => {
  const { ViewBand } = await import("./sections/Views");
  const me = { first_name: "Проба", last_name: "Руководитель группы", role: "team_lead" };
  await act(async () => root.render(createElement(ViewBand, { me: me as unknown as Me })));
  expect(document.querySelector(".top-band b")!.textContent).toBe("Проба Руководитель группы");
  const line = document.querySelector(".top-band small")!.textContent!.replaceAll("\u00a0", " ");
  expect(line).toBe("Вы смотрите экран · Руководитель группы, только чтение");
});

test("ключ 1С: «скопирован» — только когда браузер скопировал", async () => {
  const { IssueWindow } = await import("./sections/OnecPart");
  await act(async () => root.render(createElement(IssueWindow, { onClose: () => undefined })));
  await act(async () =>
    document
      .querySelector("form")!
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );
  expect(document.body.textContent).toContain("проба-ключа");
  allowed = false;
  await press(t.console.onec.copy);
  expect(errors()).toEqual([t.chat.copyFailed]);
  expect(document.body.textContent).not.toContain(t.console.onec.copied);
  allowed = true;
  await press(t.console.onec.copy);
  expect(errors()).toEqual([]);
  expect(document.body.textContent).toContain(t.console.onec.copied);
});

test("голосовое: отказ виден, пауза в начале — не отказ, повтор убирает строку", async () => {
  const { default: VoicePlayer } = await import("./sections/VoicePlayer");
  const play = vi.spyOn(HTMLMediaElement.prototype, "play");
  await act(async () => root.render(createElement(VoicePlayer, { src: "/голос.ogg" })));
  play.mockRejectedValue(new DOMException("", "AbortError"));
  await press(t.chat.voicePlay);
  expect(errors()).toEqual([]);
  const knows = vi.spyOn(HTMLMediaElement.prototype, "canPlayType").mockReturnValue("probably");
  play.mockRejectedValue(new DOMException("", "NotSupportedError"));
  await press(t.chat.voicePlay);
  expect(errors()).toEqual([t.chat.voiceFailed]);
  // Старый iPhone: формат голосовых WhatsApp ему незнаком, и связь тут ни при чём.
  knows.mockReturnValue("");
  await press(t.chat.voicePlay);
  expect(errors()).toEqual([t.chat.voiceUnknown]);
  play.mockRejectedValue(new DOMException("", "NotAllowedError"));
  await press(t.chat.voicePlay);
  expect(errors()).toEqual([t.chat.voiceFailed]);
  play.mockResolvedValue(undefined);
  await press(t.chat.voicePlay);
  expect(errors()).toEqual([]);
});

// Отказ шага серым примечанием читался как текст собеседника (T62, круг 71).
test("отказ шага — строка ошибки, а не примечание", () => {
  const sources = import.meta.glob<string>("./sections/*.tsx", {
    query: "?raw",
    import: "default",
    eager: true,
  });
  const quiet = Object.entries(sources).flatMap(([file, code]) =>
    [...code.matchAll(/<(?:p|small|span|div)[^>]*>\s*\{(\w*[eE]rror|problem|refused)\}/g)]
      .filter((found) => !found[0].includes('className="error"'))
      .map((found) => `${file}: ${found[0]}`),
  );
  expect(Object.keys(sources).length).toBeGreaterThan(40);
  expect(quiet).toEqual([]);
  expect(css).toMatch(
    /\.chat-msgs \.msg :is\(\.msg-problem, \.error\) \{\s*color: var\(--danger\)/,
  );
});
