// @vitest-environment jsdom
// CRM с экрана «Домой» на iPhone: файл занимал весь экран, вернуться можно было, только закрыв
// приложение (T87, D-324). Там файл показывает окно CRM, на остальных устройствах — вкладка.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import { boxedIn, paperOf, saveFile } from "./papers";
import { PaperHost } from "./sections/PaperHost";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const asked: string[] = [];
let answer: () => Promise<{ blob: Blob; name: string }>;
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getFile: (path: string) => {
    asked.push(path);
    return answer();
  },
}));

const pdf = () => new Blob(["%PDF-1.4"], { type: "application/pdf" });
const shared: File[][] = [];
let share: () => Promise<void>;
let root: Root;

function phone(standalone: boolean | undefined, canShare: ((data: object) => boolean) | undefined) {
  vi.stubGlobal("navigator", {
    ...{ userAgent: "iPhone", standalone, canShare },
    share: ({ files }: { files: File[] }) => {
      shared.push(files);
      return share();
    },
  });
}

async function show(...links: Partial<HTMLAnchorElement>[]) {
  const page = document.createElement("div");
  const host = document.createElement("div");
  for (const link of links) page.append(Object.assign(document.createElement("a"), link));
  document.body.replaceChildren(page, host);
  root = createRoot(host);
  await act(async () => root.render(createElement(PaperHost)));
}

// true — ссылку открывает браузер.
async function press(at = 0) {
  const event = new MouseEvent("click", { bubbles: true, cancelable: true });
  await act(async () => void document.querySelectorAll("a")[at].dispatchEvent(event));
  return !event.defaultPrevented;
}
const button = () => document.querySelector<HTMLButtonElement>("dialog .actions button")!;
const hand = () => act(async () => button().click());
const waybill = { href: "/api/v1/orders/7/files/3?view=1", target: "_blank" };

beforeEach(() => {
  asked.length = 0;
  shared.length = 0;
  answer = () => Promise.resolve({ blob: pdf(), name: "Накладная 4771.pdf" });
  share = () => Promise.resolve();
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    setTimeout(() => this.dispatchEvent(new Event("close")));
  };
  Element.prototype.scrollIntoView = () => undefined;
  phone(true, () => true);
});
afterEach(async () => {
  await act(async () => root?.unmount());
  vi.unstubAllGlobals();
});

test("своё окно нужно только приложению iPhone, которое умеет отдать файл", () => {
  expect(boxedIn()).toBe(true);
  for (const [alone, can] of [
    [false, () => true],
    [undefined, () => true],
    [true, () => false],
    [true, undefined],
  ] as const) {
    phone(alone, can);
    expect(boxedIn()).toBe(false);
  }
});

test("файл CRM — адрес API, который открывает вкладка или скачивает браузер", async () => {
  await show(
    waybill,
    { href: "/api/v1/chat/media/5", download: "скан.jpg" },
    { href: "/api/v1/orders/7" },
    { href: "https://wa.me/77000000000", target: "_blank" },
    { href: "https://example.kz/api/file", target: "_blank" },
    { href: "/#/orders", target: "_blank" },
  );
  const found = [...document.querySelectorAll("a")].map((link) => paperOf(link));
  expect(found).toEqual([
    { href: waybill.href, name: "" },
    { href: "/api/v1/chat/media/5", name: "скан.jpg" },
    ...[null, null, null, null],
  ]);
  // Нажали значок внутри ссылки.
  const icon = document.createElement("span");
  document.querySelector("a")!.append(icon);
  expect(paperOf(icon)?.href).toBe(waybill.href);
  expect(paperOf(document.body)).toBeNull();
});

test("накладная: окно с именем файла, кнопка отдаёт сам файл меню iPhone", async () => {
  await show(waybill);
  expect(await press()).toBe(false);
  expect(asked).toEqual([waybill.href]);
  expect(document.querySelector("dialog h2")!.textContent).toBe("Накладная 4771.pdf");
  expect(button().textContent).toBe(t.paper.hand);
  await hand();
  expect(shared).toHaveLength(1);
  expect(shared[0][0]).toMatchObject({ name: "Накладная 4771.pdf", type: "application/pdf" });
  // Окно остаётся: после печати файл ещё отправляют.
  expect(document.querySelector("dialog")!.open).toBe(true);
  expect(document.querySelector(".paper-photo")).toBeNull();
});

test("фото видно в окне, имя из ссылки важнее имени из ответа", async () => {
  answer = () => Promise.resolve({ blob: new Blob(["x"], { type: "image/jpeg" }), name: "file" });
  await show({ href: "/api/v1/chat/media/5", download: "скан.jpg" });
  await press();
  expect(document.querySelector("dialog h2")!.textContent).toBe("скан.jpg");
  expect(document.querySelector(".paper-photo")!.getAttribute("src")).toBe("/api/v1/chat/media/5");
});

test("файла нет: причина и повтор, кнопка ждёт файл", async () => {
  answer = () => Promise.reject(new ApiError(502, "server_error"));
  await show(waybill);
  await press();
  expect(button().disabled).toBe(true);
  expect(document.querySelector("dialog .error")!.textContent).toContain(t.errors.server_error);
  answer = () => Promise.resolve({ blob: pdf(), name: "a.pdf" });
  const again = [...document.querySelectorAll<HTMLButtonElement>("dialog button")].find(
    (one) => one.textContent === t.retry,
  )!;
  await act(async () => again.click());
  expect(asked).toHaveLength(2);
  expect(button().disabled).toBe(false);
  expect(document.querySelector("dialog .error")).toBeNull();
});

test("закрыли меню — не ошибка, меню не открылось — сказано", async () => {
  await show(waybill);
  await press();
  for (const [name, said] of [
    ["AbortError", false],
    ["InvalidStateError", false],
    ["NotAllowedError", true],
  ] as const) {
    share = () => Promise.reject(new DOMException("", name));
    await hand();
    expect(document.querySelector("dialog .error") !== null, name).toBe(said);
  }
  expect(document.querySelector("dialog .error")!.textContent).toContain(t.paper.failed);
});

test("отчёт и прайс: собранный файл идёт в то же окно", async () => {
  await show();
  await act(async () => saveFile(pdf(), "Прайс.pdf"));
  expect(asked).toEqual([]);
  expect(document.querySelector("dialog h2")!.textContent).toBe("Прайс.pdf");
  await hand();
  expect(shared[0][0].name).toBe("Прайс.pdf");
  // Экран заблокирован, окна нет: файл не пропадает, его берёт браузер.
  await act(async () => root.unmount());
  const saved: string[] = [];
  vi.stubGlobal("URL", { createObjectURL: () => "blob:1", revokeObjectURL: () => undefined });
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click");
  click.mockImplementation(function (this: HTMLAnchorElement) {
    saved.push(this.download);
  });
  saveFile(pdf(), "Отчёт.xlsx");
  click.mockRestore();
  expect(saved).toEqual(["Отчёт.xlsx"]);
});

test("компьютер и Android: файл открывает браузер, окна нет", async () => {
  phone(undefined, () => true);
  await show(waybill);
  document.querySelector("a")!.addEventListener("click", (event) => {
    expect(event.defaultPrevented).toBe(false);
    event.preventDefault();
  });
  await press();
  expect(asked).toEqual([]);
  expect(document.querySelector("dialog")).toBeNull();
});
