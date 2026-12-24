// @vitest-environment jsdom
// Кто пишет (T62, круг 87): «Proba ✨» — имя из WhatsApp. Компания и подпись телефона из карточки
// говорят, что это главный бухгалтер кафе.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import Chat from "./sections/Chat";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const talk = vi.hoisted(() => ({
  ...{ id: 5, title: "Proba ✨", phone: "+77011110002", client_id: 3, client: "Кафе" },
  ...{ contact: "главный бухгалтер", channel: "Проба", channel_id: 1, channel_kind: "whatsapp" },
  ...{ address: "", is_personal: false, is_staff: false, human_only: false, lead: false },
  ...{ last_text: "Счёт", last_kind: "text", last_at: "2026-12-01T08:05:00Z", unread: 0 },
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/channels"))
      return Promise.resolve({ items: [{ id: 1, title: "Проба", mode: "send" }], people: [] });
    if (path.endsWith("/dialogs")) return Promise.resolve({ items: [talk], total: 1, waiting: 0 });
    if (path.endsWith("/dialogs/5/messages"))
      return Promise.resolve({
        ...{ dialog: talk, can_send: false, can_transcribe: false, stopped: false, items: [] },
        ...{ pinned: [], starred: [], compose: {} },
      });
    return new Promise(() => undefined);
  },
}));

let root: Root;
beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});
const words = (place: string) =>
  [...document.querySelectorAll(place)].at(-1)!.textContent!.replaceAll("\u00a0", " ");

test("строка списка и шапка называют компанию, затем человека", async () => {
  const me = { menu: ["chat"], actions: ["chat.work"] };
  await act(async () => root.render(createElement(Chat, { me: me as never })));
  expect(words(".chat-row small")).toBe("Кафе · главный бухгалтер · Проба");
  await act(async () => document.querySelector<HTMLElement>(".chat-row")!.click());
  expect(words(".chat-who small")).toBe("+7 701 111 00 02 · Кафе · главный бухгалтер · Проба");
});
