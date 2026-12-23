// @vitest-environment jsdom
// Файлы на медленной связи (T62, круг 67). Фото к претензии уходили по одному и молча: кнопка
// серела, и человек не знал, идёт ли отправка.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import { StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const AT = "2026-12-01T08:05:00Z";
const claim = (photos: number, status = "check") => ({
  ...{ id: 4, status, client: { id: 3, name: "Проба" }, deal_id: 5, owner: "Проба", batch: "" },
  ...{ order_id: null, order_open: false, product: null, problem: "недовес", check_note: "" },
  ...{ checked_at: null, decision: "", source: "", decision_note: "", decided_at: null },
  ...{ execution_note: "", executed_at: null, created_at: AT, due_at: AT, late: false },
  photos: Array.from({ length: photos }, (_, at) => ({ id: at + 1, name: `${at}.jpg` })),
});
const order = {
  ...{ id: 7, client_id: 3, client_name: "Проба", stage: "documents", docs: "with", note: "" },
  ...{ price_type_id: null, deferral_days: 0, files: [], history: [], total: "1.00", checks: [] },
  ...{ stock_at: null, lines_items: [], actions: ["upload"] },
};
type Step = { path: string; name: string; done: (v: unknown) => void; fail: (p: unknown) => void };
const net = vi.hoisted(() => ({ steps: [] as unknown[], claim: null as unknown }));
const steps = net.steps as Step[];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) => {
    if (path.endsWith("/claims/4")) return Promise.resolve(net.claim);
    if (path.endsWith("/orders/7")) return Promise.resolve(order);
    if (path.endsWith("/orders/setup")) return Promise.resolve({ price_types: [], reasons: [] });
    if (path.endsWith("/library")) return Promise.resolve({ items: [], total: 0 });
    return new Promise(() => undefined);
  },
  upload: (path: string, file: File) =>
    new Promise((done, fail) =>
      net.steps.push({ path: path.replace("/api/v1", ""), name: file.name, done, fail }),
    ),
}));

let root: Root;
beforeEach(() => {
  steps.length = 0;
  net.claim = claim(0);
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  Element.prototype.scrollIntoView = () => undefined;
  window.matchMedia = (() => ({
    matches: false,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as never;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const me = {
  role: "director",
  menu: ["claims", "documents", "orders"],
  actions: ["claims.create", "claims.check", "library.edit"],
};
const show = (Part: unknown, props: object, view = "") =>
  act(async () => {
    const screen = createElement(Part as ComponentType<Record<string, unknown>>, { me, ...props });
    root.render(createElement(StartView, { value: view }, screen));
  });
const field = () => document.querySelector<HTMLInputElement>("input[type=file]")!;
const pick = (...names: string[]) =>
  act(async () => {
    const files = names.map((name) => new File(["x"], name));
    Object.defineProperty(field(), "files", { value: files, configurable: true });
    field().dispatchEvent(new Event("change", { bubbles: true }));
  });
const buttons = () => [...document.querySelectorAll("button")].map((one) => one.textContent);
const answer = (at: number, kind: "done" | "fail", value: unknown) =>
  act(async () => steps[at][kind](value));

test("3 фото претензии уходят по очереди, виден счёт, каждое встаёт сразу", async () => {
  const { ClaimWindow } = await import("./sections/Claims");
  await show(ClaimWindow, { claimId: 4, onClose: () => undefined });
  expect(field().multiple).toBe(true);
  await pick("мешок.jpg", "этикетка.jpg", "партия.jpg");
  expect(steps.map((step) => step.name)).toEqual(["мешок.jpg"]);
  expect(buttons()).toContain(t.sendingFile(1, 3));
  await answer(0, "done", claim(1));
  expect(document.querySelectorAll(".claim-photos img")).toHaveLength(1);
  expect(buttons()).toContain(t.sendingFile(2, 3));
  // Одно фото не принято: остальные уходят, причина названа с именем файла.
  await answer(1, "fail", new ApiError(422, "file_too_big"));
  await answer(2, "done", claim(2));
  expect(steps.map((step) => step.name)).toEqual(["мешок.jpg", "этикетка.jpg", "партия.jpg"]);
  expect(document.querySelectorAll(".claim-photos img")).toHaveLength(2);
  expect(document.querySelector("p.error")?.textContent).toContain(
    t.filesFailed(["этикетка.jpg"], t.errors.file_too_big),
  );
  expect(document.body.textContent).not.toContain(t.saved);
  expect(buttons()).toContain(t.claims.addPhoto);
});

test("1 причина на все фото стоит 1 раз; претензия ушла дальше — остальные не шлём", async () => {
  const { ClaimWindow } = await import("./sections/Claims");
  await show(ClaimWindow, { claimId: 4, onClose: () => undefined });
  await pick("а.jpg", "б.jpg");
  await answer(0, "fail", new ApiError(422, "too_many_photos"));
  await answer(1, "fail", new ApiError(422, "too_many_photos"));
  expect(document.querySelector("p.error")?.textContent).toContain(
    t.filesFailed(["а.jpg", "б.jpg"], t.errors.too_many_photos),
  );
  net.claim = claim(0, "decision");
  await pick("в.jpg", "г.jpg");
  await answer(2, "fail", new ApiError(409, "claim_stage"));
  expect(steps).toHaveLength(3);
  expect(document.querySelector("p.error")?.textContent ?? "").not.toContain("в.jpg");
  expect(document.body.textContent).toContain(t.stepGone);
});

test("«Документы»: на кнопке видно, какой файл уходит", async () => {
  const { default: Documents } = await import("./sections/Documents");
  await show(Documents, {}, "active");
  await pick("а.pdf", "б.pdf");
  expect(buttons()).toContain(t.sendingFile(1, 2));
  await answer(0, "done", {});
  expect(buttons()).toContain(t.sendingFile(2, 2));
  await answer(1, "done", {});
  expect(buttons()).toContain(t.library.upload);
});

test("документ 1С к заказу: кнопка говорит, что файл уходит", async () => {
  const { default: OrderWindow } = await import("./sections/OrderWindow");
  await show(OrderWindow, { orderId: 7, onClose: () => undefined });
  const press = (text: string) =>
    act(async () => {
      const found = [...document.querySelectorAll("button")];
      found
        .filter((one) => one.textContent === text)
        .at(-1)!
        .click();
    });
  await press(t.orders.actions.upload);
  await pick("Счёт.pdf");
  await press(t.orders.actions.upload);
  expect(steps.map((step) => step.path)).toEqual(["/orders/7/files"]);
  expect(buttons()).toContain(t.sendingFile(1, 1));
});
