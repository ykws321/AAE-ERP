// Круг 120 (T62): на сайте компании не было ни телефона, ни WhatsApp, ни почты, а раздел «Сайт»
// об этом молчал. Теперь он предупреждает в каждом представлении и ведёт к полям.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { StartView } from "./nav";
import { t } from "./strings";
import Site from "./sections/Site";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let contacts: Record<string, string> = {};
const field = (key: string, kind: string) => ({ key, max: 200, kind });
const site = () => ({
  ...{ url: "", key_set: true, price_type_id: null, price_types: [], problems: [] },
  draft: {
    ...{ layout: "palette", contacts, company: {}, texts: {}, cats: [] },
    ...{ products: [], tasks: [], hits: [] },
  },
  ...{ unpublished: [], draft_at: null, draft_by: "", draft_by_agent: false, version: null },
  ...{ versions: [], pushed_at: null, push_error: "", leads_at: null, leads_error: "" },
  ...{ can_publish: true, can_settings: false, photos: [] },
  schema: {
    ...{ layouts: ["palette", "task"], company: [], texts: [] },
    contacts: [field("phone", "phone"), field("address", "text")],
  },
});
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) =>
    path === "/api/v1/site" ? Promise.resolve(site()) : new Promise(() => undefined),
  postJson: () => new Promise(() => undefined),
}));

let root: Root;
beforeEach(() => {
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});
const open = async (view: string, values: Record<string, string>) => {
  contacts = values;
  await act(async () => root.render(null));
  await act(async () =>
    root.render(createElement(StartView, { value: view }, createElement(Site))),
  );
};
const warns = () =>
  document.querySelector(".site-status")!.textContent!.includes(t.site.noContacts);
const button = () =>
  [...document.querySelectorAll("button")].find((item) => item.textContent === t.site.toContacts);

it("нет телефона, WhatsApp и почты — раздел говорит об этом; адрес связи не заменяет", async () => {
  const empty: Record<string, string>[] = [{}, { phone: "  ", address: "Алматы" }];
  for (const values of empty) {
    await open("versions", values);
    expect(warns()).toBe(true);
  }
  for (const key of ["phone", "whatsapp", "email"]) {
    await open("versions", { [key]: "есть" });
    expect(warns(), key).toBe(false);
    expect(button()).toBeUndefined();
  }
});

it("кнопка ведёт к полям, а вписанный телефон снимает предупреждение сразу", async () => {
  await open("versions", {});
  await act(async () => button()!.click());
  // Поля уже на экране: кнопки нет, предупреждение стоит, пока связи нет.
  expect([warns(), button()]).toEqual([true, undefined]);
  const input = document.querySelector<HTMLInputElement>("input[type=tel]")!;
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  await act(async () => {
    set.call(input, "+7 727 000 00 00");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(warns()).toBe(false);
});
