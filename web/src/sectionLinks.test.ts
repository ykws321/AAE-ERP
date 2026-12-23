// @vitest-environment jsdom
// Экран отправляет в другой раздел — рядом кнопка туда (T62, круг 57). Раньше «Соберите прайс в
// разделе „Прайс“» было только словами: человек закрывал окно и искал раздел в меню сам.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { MenuCodes, OpenSection, StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const none = { items: [], total: 0, waiting: 0, counts: {} };
const net = vi.hoisted(() => ({ dialogs: [] as object[] }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    const url = path.replace("/api/v1", "");
    const alert = { channel_id: 1, title: "Проба", reason: "", paused_at: "2026-12-01T08:05:00Z" };
    const answers: Record<string, unknown> = {
      "/chat/pauses": { items: [alert] },
      "/chat/channels": { items: [], defaults: {} },
      "/campaigns/setup": { can_work: true, channels: [], segments: [], price_types: [] },
      "/today": { sales: false, number_alerts: [alert] },
      "/prices/lists": [],
      "/chat/dialogs": { items: net.dialogs, total: net.dialogs.length, waiting: 0 },
    };
    return Promise.resolve(answers[url] ?? none);
  },
}));

let root: Root;
const open = vi.fn();
const show = async (screen: ComponentType<never>, props: object, menu: string[], view = "") => {
  const body = createElement(screen as ComponentType<object>, props);
  const placed = createElement(StartView, { value: view }, body);
  await act(async () =>
    root.render(
      createElement(
        OpenSection,
        { value: open },
        createElement(MenuCodes, { value: menu }, placed),
      ),
    ),
  );
  await act(async () => vi.advanceTimersByTimeAsync(500));
};
const link = (name: string) =>
  [...document.querySelectorAll("button")].find(
    (button) => button.textContent === t.shell.openPlace(name),
  );

beforeEach(() => {
  vi.useFakeTimers();
  open.mockClear();
  net.dialogs = [];
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.open = false;
  };
  Element.prototype.scrollIntoView = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
});

const cases: [string, () => Promise<{ default: unknown }>, object, string, string[], string][] = [
  [
    "окно прайса без шаблонов",
    () => import("./sections/PriceListWindow"),
    { dialogId: 1, onClose: () => {} },
    t.menuShort.prices,
    ["prices", "build"],
    "",
  ],
  [
    "библиотека без файлов",
    () => import("./sections/LibraryWindow"),
    { onClose: () => {}, onPick: () => {} },
    t.menuShort.documents,
    ["documents"],
    "",
  ],
  [
    "консоль",
    () => import("./sections/Console"),
    {},
    t.chat.numbers,
    ["chat", "numbers"],
    "numbers",
  ],
  [
    "кампании без номера",
    () => import("./sections/Campaigns"),
    {},
    t.chat.numbers,
    ["chat", "numbers"],
    "draft",
  ],
];
test.each(cases)("%s: кнопка ведёт в раздел", async (_, load, props, name, place, view) => {
  const { default: Screen } = await load();
  await show(Screen as ComponentType<never>, props, [place[0]], view);
  const button = link(name);
  expect(button).toBeDefined();
  await act(async () => button!.click());
  expect(open.mock.calls[0].filter(Boolean)).toEqual(place);
});

test.each(cases)(
  "%s: раздела нет в меню — нет и кнопки",
  async (_, load, props, name, __, view) => {
    const { default: Screen } = await load();
    await show(Screen as ComponentType<never>, props, ["my_day"], view);
    expect(document.body.textContent).not.toBe("");
    expect(link(name)).toBeUndefined();
  },
);

test("библиотека: поиск без ответа не говорит, что файлов нет", async () => {
  const { default: Screen } = await import("./sections/LibraryWindow");
  await show(Screen as ComponentType<never>, { onClose: () => {}, onPick: () => {} }, [
    "documents",
  ]);
  expect(document.body.textContent).toContain(t.chat.libraryEmpty);
  const field = document.querySelector<HTMLInputElement>("input[type=search]")!;
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, "щщщ");
  await act(async () => void field.dispatchEvent(new Event("input", { bubbles: true })));
  await act(async () => vi.advanceTimersByTimeAsync(500));
  expect(document.body.textContent).toContain(t.library.nothing);
  expect(document.body.textContent).not.toContain(t.chat.libraryEmpty);
});

// Выбранные строки стоят в списке всегда. Раньше с ними пустой ответ поиска молчал, а окно
// «Переслать» молчало и без них.
test("«Переслать»: поиск без ответа говорит об этом, выбранный диалог на месте", async () => {
  net.dialogs = [{ id: 5, title: "Проба", chat_name: "Проба", client: null, channel: "Номер" }];
  const { default: Screen } = await import("./sections/ForwardWindow");
  await show(Screen as ComponentType<never>, { messages: [1], onClose: () => {} }, ["chat"]);
  expect(document.body.textContent).not.toContain(t.chat.nothingFound);
  await act(async () => document.querySelector<HTMLInputElement>("fieldset input")!.click());
  net.dialogs = [];
  const field = document.querySelector<HTMLInputElement>("input[type=search]")!;
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, "щщщ");
  await act(async () => void field.dispatchEvent(new Event("input", { bubbles: true })));
  await act(async () => vi.advanceTimersByTimeAsync(500));
  expect(document.querySelectorAll("fieldset input")).toHaveLength(1);
  expect(document.body.textContent).toContain(t.chat.nothingFound);
});
