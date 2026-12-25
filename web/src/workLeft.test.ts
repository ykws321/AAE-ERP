// Отключить сотрудника и передать его работу — 2 разных раздела. Связи не было: клиенты
// оставались за тем, кто больше не войдёт (T62, круг 59).
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { workSum } from "./deals";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let work: { status: number; body: unknown };
let asked: string[];
let roles = ["manager"];
const FULL = {
  user_id: 7,
  name: "Дана Демо",
  deals: 3,
  tasks: 2,
  rhythm: 1,
  orders: 4,
  waiting: 5,
  samples: 6,
  active: true,
  people: [{ id: 8, name: "Алия", deals: 3, away: false }],
};
const NONE = { ...FULL, deals: 0, tasks: 0, rhythm: 0, orders: 0, waiting: 0, samples: 0 };
const answer = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
const person = (over = {}) => ({
  id: 7,
  email: "dana@example.kz",
  first_name: "Дана",
  last_name: "Демо",
  role: "manager",
  is_active: true,
  last_login: null,
  totp_on: null,
  ...over,
});
const text = () => document.body.textContent ?? "";
const button = (name: string) =>
  [...document.querySelectorAll("button")].find((item) => item.textContent?.trim() === name);
const click = (item?: HTMLElement | null) =>
  act(async () => {
    expect(item).toBeTruthy();
    item?.click();
    await new Promise((done) => setTimeout(done, 0));
  });

async function openPerson(over = {}) {
  vi.stubGlobal("fetch", async (path: string, options?: RequestInit) => {
    asked.push(`${options?.method ?? "GET"} ${path} ${options?.body ?? ""}`.trim());
    if (path === "/api/v1/users") return answer({ me: 1, roles, items: [person(over)] });
    if (path.endsWith("/transfer")) {
      work = { status: 200, body: NONE };
      return answer(FULL);
    }
    if (path.startsWith("/api/v1/deals/work/")) return answer(work.body, work.status);
    if (path.startsWith("/api/v1/deals/meta"))
      return answer({ people: [{ id: 7, name: "Дана Демо" }, { id: 8, name: "Нурлан Демо" }] }); // prettier-ignore
    return answer({ items: [] });
  });
  const { default: Access } = await import("./sections/Access");
  await act(async () => {
    root.render(createElement(Access));
    await new Promise((done) => setTimeout(done, 20));
  });
  await click(
    [...document.querySelectorAll("button")].find((b) => b.textContent?.includes("Дана")),
  );
}
const working = () => document.querySelector<HTMLInputElement>('.check input[type="checkbox"]');

beforeEach(() => {
  asked = [];
  roles = ["manager"];
  work = { status: 200, body: FULL };
  document.cookie = "csrftoken=probe";
  // jsdom не умеет открывать окна.
  HTMLDialogElement.prototype.showModal = function open() {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function close() {
    this.removeAttribute("open");
    this.dispatchEvent(new Event("close"));
  };
  Element.prototype.scrollIntoView = () => undefined;
  const place = document.createElement("div");
  document.body.append(place);
  root = createRoot(place);
});
afterEach(() => {
  act(() => root.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

it("shows the open work as soon as the employee is unticked and hands it over", async () => {
  await openPerson();
  expect(text()).not.toContain(t.access.workLeft);
  expect(asked.some((line) => line.includes("/deals/work/"))).toBe(false);
  await click(working());
  expect(text()).toContain(t.roleDay.transferWhat(FULL));
  expect(text()).toContain(t.access.workLeft);

  await click(button(t.roleDay.transferDo));
  expect(text()).toContain(t.roleDay.transferTitle("Дана Демо"));
  const select = [...document.querySelectorAll("select")].at(-1)!;
  await act(async () => {
    select.value = "8";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await click([...document.querySelectorAll<HTMLElement>("button.primary")].at(-1));
  expect(asked).toContain('POST /api/v1/deals/work/7/transfer {"to_id":8}');
  await click(
    [...document.querySelectorAll<HTMLElement>(".modal-head button:last-of-type")].at(-1),
  );
  expect(text()).not.toContain(t.access.workLeft); // передали — строка ушла, окно сотрудника на месте
  expect(working()).toBeTruthy();
});

it("reminds about the work of an employee who is already off", async () => {
  await openPerson({ is_active: false });
  expect(text()).toContain(t.access.workLeft);
});

it("shows the open work when the new role does not lead deals", async () => {
  roles = ["manager", "storekeeper", "team_lead"];
  await openPerson();
  const pick = async (role: string) => {
    const select = document.querySelector<HTMLSelectElement>("dialog select")!;
    await act(async () => {
      select.value = role;
      select.dispatchEvent(new Event("change", { bubbles: true }));
      await new Promise((done) => setTimeout(done, 0));
    });
  };
  await pick("team_lead");
  expect(asked.some((line) => line.includes("/deals/work/"))).toBe(false);
  await pick("storekeeper");
  expect(text()).toContain(t.roleDay.transferWhat(FULL));
  expect(text()).toContain(t.access.workLeftRole);
  await click(working()); // и роль сменили, и отключили: важнее, что он не войдёт
  expect(text()).toContain(t.access.workLeft);
  expect(text()).not.toContain(t.access.workLeftRole);
});

it("is silent when there is no work or no right to move it", async () => {
  work = { status: 200, body: NONE };
  await openPerson({ is_active: false });
  expect(text()).not.toContain(t.access.workLeft);
});

it("hides the line from the one who may not hand over, but tells about a failure", async () => {
  work = { status: 403, body: { error: "forbidden" } };
  await openPerson({ is_active: false });
  expect(text()).not.toContain(t.access.workLeft);
  expect(document.querySelector(".error")).toBeNull();
});

it("tells when the work could not be read", async () => {
  work = { status: 500, body: { error: "server" } };
  await openPerson({ is_active: false });
  expect(document.querySelector(".error")).toBeTruthy();
});

it("names only the parts the employee has", () => {
  const { transferWhat, transferDone } = t.roleDay;
  expect(transferWhat({ ...NONE, waiting: 2 })).toBe("Клиентов ждут товар:\u00a02.");
  expect(transferWhat({ ...NONE, deals: 1, samples: 3 })).toBe(
    "Открытых сделок:\u00a01. Заявок на образцы:\u00a03.",
  );
  expect(transferDone({ ...NONE, orders: 4 })).toBe("Передано. Заказов:\u00a04.");
  // Осталось только ожидание товара: работа есть, строка в окне нужна.
  for (const part of ["deals", "tasks", "rhythm", "orders", "waiting", "samples"] as const)
    expect(workSum({ ...NONE, [part]: 1 })).toBe(1);
  expect(workSum(NONE)).toBe(0);
});
