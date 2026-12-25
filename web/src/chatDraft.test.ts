// @vitest-environment jsdom
// Недописанный ответ клиенту и правки сайта (D-210, T62, круг 52). Менеджер набирал ответ, заходил
// в другой диалог — и набранное исчезало. «Сайт» терял правки при уходе в другой раздел.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { StartView } from "./nav";
import Chat from "./sections/Chat";
import Site from "./sections/Site";
import { t } from "./strings";
import { draftFiles, draftText, forgetTyped } from "./typed";
import type { ChatStart } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-01T08:05:00Z";
const dialog = (id: number) => ({
  ...{ id, title: `Проба ${id}`, phone: "", client: "", channel: "Проба", channel_id: 1 },
  ...{ last_text: `Последнее ${id}`, last_kind: "text", last_at: AT, unread: 0 },
  ...{ channel_kind: "whatsapp", client_id: null, is_personal: false },
});
const message = () => ({
  ...{
    id: 9,
    direction: "out",
    origin: "crm",
    kind: "text",
    subject: "",
    text: "Отправлено раньше",
  },
  ...{ status: "sent", author: "", sent_at: new Date().toISOString(), media: null },
  ...{ media_error: false, transcript: "", transcript_error: "", transcribing: false, fail: "" },
  ...{ due_at: null, held: false, call_state: "", call_video: false, quote: null, reactions: {} },
  ...{ edited: false, original_text: "", deleted: "", pinned: false, starred: false },
  ...{ forwarded: false, contacts: [], library_id: null },
});
const site = {
  ...{ url: "", key_set: true, price_type_id: null, price_types: [], problems: [] },
  draft: { layout: "palette", contacts: {}, company: {}, texts: {}, cats: [], products: [] },
  ...{ unpublished: [], draft_at: null, draft_by: "", draft_by_agent: false, version: null },
  ...{ versions: [], pushed_at: null, push_error: "", leads_at: null, leads_error: "" },
  ...{ can_publish: true, can_settings: false, photos: [] },
  schema: { layouts: ["palette", "task"], contacts: [], company: [], texts: [] },
};
type Post = { path: string; body: Record<string, unknown> };
const net = vi.hoisted(() => ({
  posts: [] as { path: string; body: Record<string, unknown> }[],
  answer: (() => Promise.resolve({})) as () => Promise<unknown>,
  // Черновики агента в консоли; null — связи нет.
  drafts: false as boolean | null,
  last: "out", // чьё сообщение последнее
}));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/channels"))
      return Promise.resolve({ items: [{ id: 1, title: "Проба", mode: "send" }], people: [] });
    if (path.endsWith("/dialogs"))
      return Promise.resolve({ items: [dialog(1), dialog(2)], total: 2, waiting: 0 });
    if (path.endsWith("/messages"))
      return Promise.resolve({
        ...{ dialog: dialog(Number(path.split("/").at(-2))), can_send: true, stopped: false },
        ...{
          can_transcribe: false,
          compose: { blocked: "" },
          items: [{ ...message(), direction: net.last }],
        },
        ...{ pinned: [], starred: [] },
      });
    if (path === "/api/v1/agent/policy") {
      const drafts_on = net.drafts;
      return drafts_on === null
        ? Promise.reject(new Error("нет связи"))
        : Promise.resolve({ drafts_on });
    }
    return path === "/api/v1/site" ? Promise.resolve(site) : new Promise(() => undefined);
  },
  postJson: (path: string, body: Post["body"]) => {
    net.posts.push({ path, body });
    return net.answer();
  },
  upload: (path: string, file: File, more: Post["body"]) => {
    net.posts.push({ path, body: { ...more, file: file.name } });
    return net.answer();
  },
}));

let root: Root;
beforeEach(() => {
  net.posts = [];
  net.drafts = false;
  net.last = "out";
  net.answer = () => Promise.resolve({});
  forgetTyped();
  Element.prototype.scrollIntoView = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const me = { menu: ["chat"], actions: ["chat.work"] } as never;
const open = (start?: ChatStart) =>
  act(async () => root.render(createElement(Chat, { me, start })));
const rows = () => [...document.querySelectorAll<HTMLElement>(".chat-row")];
const to = (index: number) => act(async () => rows()[index].click());
const line = (index: number) => rows()[index].querySelector("span")!.textContent;
const field = () => document.querySelector<HTMLTextAreaElement>("form textarea")!;
const put = (box: HTMLInputElement | HTMLTextAreaElement, value: string) =>
  act(async () => {
    const kind = box instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(kind.prototype, "value")!.set!.call(box, value);
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
const send = () =>
  act(async () =>
    document.querySelector<HTMLElement>(`button[aria-label="${t.chat.send}"]`)!.click(),
  );

test("ушли в другой диалог и вернулись: ответ на месте, строка списка о нём говорит", async () => {
  await open();
  await to(0);
  await put(field(), "Цена 1 250 ₸");
  expect(line(0)).toBe("Последнее 1");
  await to(1);
  expect([field().value, line(0)]).toEqual(["", t.chat.unfinished("Цена 1 250 ₸")]);
  await to(0);
  expect(field().value).toBe("Цена 1 250 ₸");
});

test("открытый диалог стоит в списке со своим последним сообщением: ответ виден в поле", async () => {
  await open();
  await to(0);
  await put(field(), "Цена");
  await act(async () => {
    const kind = document.querySelector<HTMLSelectElement>(
      ".chat-list select:last-of-type, select",
    )!;
    kind.value = kind.options[1].value;
    kind.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(line(0)).toBe("Последнее 1");
});

test("правка отправленного не стирает недописанный ответ", async () => {
  await open();
  await to(0);
  await put(field(), "Цена");
  await act(async () => document.querySelector<HTMLElement>(".msg-more")!.click());
  const edit = [...document.querySelectorAll<HTMLElement>("button")].find(
    (button) => button.textContent === t.chat.edit,
  )!;
  await act(async () => edit.click());
  expect(field().value).toBe("Отправлено раньше");
  await put(field(), "Отправлено раньше!");
  expect(draftText(1)).toBe("Цена");
  const cancel = new KeyboardEvent("keydown", { key: "Escape", bubbles: true });
  await act(async () => void field().dispatchEvent(cancel));
  expect(field().value).toBe("Цена");
  await to(1);
  await to(0);
  expect(field().value).toBe("Цена");
});

test("отправленный ответ в поле не возвращается", async () => {
  await open();
  await to(0);
  await put(field(), "Цена");
  let done: (value: unknown) => void = () => undefined;
  net.answer = () => new Promise((resolve) => (done = resolve));
  await send();
  // Ответ в пути: ушли и вернулись — его не отправят 2-й раз.
  await to(1);
  await to(0);
  expect(field().value).toBe("");
  await act(async () => done({}));
  expect(draftText(1)).toBe("");
  expect(net.posts.map((post) => post.body.text)).toEqual(["Цена"]);
});

test("отправка не удалась: ответ ждёт в диалоге", async () => {
  await open();
  await to(0);
  await put(field(), "Цена");
  net.answer = () => Promise.reject(new Error("нет связи"));
  await send();
  await to(1);
  await to(0);
  expect(field().value).toBe("Цена");
});

// Связь медленная: человек пишет дальше, пока прошлое сообщение идёт (круг 53).
test("набранное, пока ответ шёл, остаётся в поле: уходит только отправленное", async () => {
  await open();
  await to(0);
  await put(field(), "Цена 1 250 ₸");
  let done: (value: unknown) => void = () => undefined;
  let fail: (problem: unknown) => void = () => undefined;
  net.answer = () => new Promise((resolve, reject) => ([done, fail] = [resolve, reject]));
  await send();
  await put(field(), "Цена 1 250 ₸ доставка завтра");
  await act(async () => done({}));
  expect([field().value, draftText(1)]).toEqual(["доставка завтра", "доставка завтра"]);
  // Не ушло — в поле и в черновике всё, что набрано.
  await send();
  await put(field(), "доставка завтра до обеда");
  await act(async () => fail(new Error("нет связи")));
  expect([field().value, draftText(1)]).toEqual(Array(2).fill("доставка завтра до обеда"));
  // Поле переписали целиком: чужого из него не вырезаем.
  await send();
  await put(field(), "Другой ответ");
  await act(async () => done({}));
  expect(field().value).toBe("Другой ответ");
});

test("2 файла: 1-й ушёл, 2-й нет — подпись не уйдёт 2-й раз, добавленный файл ждёт", async () => {
  await open();
  await to(0);
  const pick = async (...names: string[]) => {
    const picker = document.querySelector<HTMLInputElement>("form input[type=file]")!;
    const files = names.map((name) => new File(["1"], name, { type: "application/pdf" }));
    Object.defineProperty(picker, "files", { value: files, configurable: true });
    await act(async () => void picker.dispatchEvent(new Event("change", { bubbles: true })));
  };
  await pick("а.pdf", "б.pdf");
  await put(field(), "Прайс и сертификат");
  const steps: { done: (value: unknown) => void; fail: (problem: unknown) => void }[] = [];
  net.answer = () => new Promise((done, fail) => steps.push({ done, fail }));
  await send();
  await act(async () => steps[0].done({}));
  expect(field().value).toBe("");
  await pick("в.pdf");
  await act(async () => steps[1].fail(new Error("нет связи")));
  expect(draftFiles(1).map((file) => file.name)).toEqual(["б.pdf", "в.pdf"]);
  expect([field().value, draftText(1)]).toEqual(["", ""]);
  await send();
  await act(async () => steps[2].done({}));
  await pick("г.pdf");
  await act(async () => steps[3].done({}));
  expect(draftFiles(1).map((file) => file.name)).toEqual(["г.pdf"]);
  expect(document.querySelector("form")!.textContent).toContain("г.pdf");
  expect(document.querySelector("form")!.textContent).not.toContain("в.pdf");
  expect(net.posts.map(({ body }) => [body.file, body.caption])).toEqual([
    ["а.pdf", "Прайс и сертификат"],
    ["б.pdf", ""],
    ["б.pdf", ""],
    ["в.pdf", ""],
  ]);
});

// Крестик снимал файл с экрана, а клиент его всё равно получал (круг 67).
test("файл в пути не убрать: крестик закрыт, видно, какой файл уходит", async () => {
  await open();
  await to(0);
  const picker = document.querySelector<HTMLInputElement>("form input[type=file]")!;
  const files = ["а.pdf", "б.pdf"].map((name) => new File(["1"], name));
  Object.defineProperty(picker, "files", { value: files, configurable: true });
  await act(async () => void picker.dispatchEvent(new Event("change", { bubbles: true })));
  const chips = () =>
    [...document.querySelectorAll(".composer-files li")].map((row) => [
      row.querySelector("span")!.textContent,
      row.querySelector("small")!.textContent === t.sendingFile(1, 1),
      row.querySelector("button")!.disabled,
    ]);
  expect(chips()).toEqual([
    ["а.pdf", false, false],
    ["б.pdf", false, false],
  ]);
  const steps: { done: (value: unknown) => void; fail: (problem: unknown) => void }[] = [];
  net.answer = () => new Promise((done, fail) => steps.push({ done, fail }));
  await send();
  expect(chips()).toEqual([
    ["а.pdf", true, true],
    ["б.pdf", false, true],
  ]);
  await act(async () => steps[0].done({}));
  expect(chips()).toEqual([["б.pdf", true, true]]);
  // Не ушёл — его снова можно убрать.
  await act(async () => steps[1].fail(new Error("нет связи")));
  expect(chips()).toEqual([["б.pdf", false, false]]);
});

test("выбранный файл ждёт вместе с ответом, убранный — нет", async () => {
  await open();
  await to(0);
  const picker = document.querySelector<HTMLInputElement>("form input[type=file]")!;
  const file = new File(["1"], "прайс.pdf", { type: "application/pdf" });
  Object.defineProperty(picker, "files", { value: [file] });
  await act(async () => void picker.dispatchEvent(new Event("change", { bubbles: true })));
  expect(draftFiles(1)).toEqual([file]);
  await to(1);
  await to(0);
  expect(document.body.textContent).toContain("прайс.pdf");
  const drop = document.querySelector<HTMLElement>(`button[aria-label="${t.chat.removeFile}"]`)!;
  await act(async () => drop.click());
  expect(draftFiles(1)).toEqual([]);
});

test("«Написать» с экрана дня кладёт текст 1 раз: после отправки он не возвращается", async () => {
  await open({ id: 1, text: "Пора заказать?", kind: "" });
  expect(field().value).toBe("Пора заказать?");
  await send();
  await to(1);
  await to(0);
  expect(field().value).toBe("");
});

test("«Сайт»: ушли из раздела с правкой — черновик записан, без правки — нет", async () => {
  const show = () =>
    act(async () => root.render(createElement(StartView, { value: "main" }, createElement(Site))));
  await show();
  await act(async () => root.render(null));
  expect(net.posts).toEqual([]);
  await show();
  await act(async () => document.querySelectorAll<HTMLElement>(".site-layout")[1].click());
  await act(async () => root.render(null));
  expect(net.posts.map((post) => post.path)).toEqual(["/api/v1/site/draft"]);
  expect(net.posts[0].body.draft).toEqual({ ...site.draft, layout: "task" });
});

// Safari до 26.2 не знает field-sizing: на таком iPhone из ответа в 5 строк видна была 1 (круг 63).
test("поле ответа растёт с текстом и в старом Safari", async () => {
  const lines = vi
    .spyOn(HTMLTextAreaElement.prototype, "scrollHeight", "get")
    .mockImplementation(function (this: HTMLTextAreaElement) {
      // Браузер не отдаёт высоту меньше той, что уже стоит у поля.
      const own = Number.parseInt(this.style.height) || 0;
      return Math.max(own, 20 + 20 * this.value.split("\n").length);
    });
  vi.stubGlobal("CSS", { supports: () => false });
  await open();
  await to(0);
  await put(field(), "Цена\nна глазурь\nи какао");
  expect(field().style.height).toBe("80px");
  await put(field(), "Цена");
  expect(field().style.height).toBe("40px");
  await act(async () => root.render(null));
  vi.stubGlobal("CSS", { supports: () => true });
  await open();
  await to(0);
  expect(field().style.height).toBe(""); // новый браузер растит поле сам
  vi.unstubAllGlobals();
  lines.mockRestore();
});

// «Чаты» открыты весь день. Включены ли черновики агента, экран узнавал 1 раз при открытии: владелец
// включил их днём, а менеджер видел их только после обновления страницы (T62, круг 123).
test("владелец включил и выключил черновики: открытые «Чаты» узнают сами", async () => {
  vi.useFakeTimers();
  net.drafts = null; // при открытии связи не было
  net.last = "in"; // клиент ждёт ответа
  await open();
  await to(0);
  const panel = () => document.querySelectorAll("aside.draft").length;
  const wait = () => act(async () => void (await vi.advanceTimersByTimeAsync(5 * 60_000 + 1000)));
  expect(panel()).toBe(0);
  net.drafts = true;
  await wait();
  expect(panel()).toBe(1);
  net.drafts = null; // сбой связи не убирает того, что включено
  await wait();
  expect(panel()).toBe(1);
  net.drafts = false;
  await wait();
  expect(panel()).toBe(0);
  vi.useRealTimers();
});
