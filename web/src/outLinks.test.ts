// @vitest-environment jsdom
// Круг 84 (T62): то, что человек захочет открыть, нажимается — сайт, почта, карта, номер.
import { act, createElement } from "react";
import type { ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { OpenClient, OpenDialog, StartView } from "./nav";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let reads: Record<string, unknown>;

beforeEach(() => {
  reads = {};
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

async function show(screen: ReactNode, view: string) {
  const inside = createElement(StartView, { value: view }, screen);
  await act(async () =>
    root.render(createElement(OpenClient.Provider, { value: () => undefined }, inside)),
  );
  await act(async () => new Promise((done) => setTimeout(done, 40)));
}
const links = (place: string) =>
  [...document.querySelectorAll<HTMLAnchorElement>(`${place} a`)].map((link) => [
    link.textContent,
    decodeURIComponent(link.href),
  ]);

const company = {
  ...{ id: 1, name: "Кафе", city: "Алматы", rubric: "", phone: "", whatsapp: "+77015556677" },
  ...{ rating: null, reviews: null, followers: null, branches: null, score: 50, fit: true },
  ...{ reasons: [], state: "new", client_id: null, client: "", dialog_id: null, outcome: "" },
  ...{ touched_by: "", touched_at: null, instagram: "", site: "", email: "", address: "" },
};

test("найденная компания показывает сайт, почту и адрес, и всё это открывается", async () => {
  const { default: Prospects } = await import("./sections/Prospects");
  reads["/prospects/setup"] = {
    criteria: [{ id: 1, name: "К", version: 1, rules: null, count: 2 }],
    ...{ channels: [], can_manage: true, can_touch: true, reasons: [], name_mark: "{название}" },
  };
  const full = {
    ...{ site: "https://cafe.example/", email: "zakup@cafe.example" },
    ...{ address: "Абая, 5", instagram: "cafe.kz" },
  };
  reads["/prospects/criteria/1/items"] = {
    items: [
      { ...company, ...full },
      { ...company, id: 2 },
    ],
    total: 2,
  };
  await show(createElement(Prospects), "");
  expect(links(".prospect-card")).toEqual([
    ["+7 701 555 66 77", "tel:+77015556677"],
    ["@cafe.kz", "https://www.instagram.com/cafe.kz/"],
    ["cafe.example", "https://cafe.example/"],
    ["zakup@cafe.example", "mailto:zakup@cafe.example"],
    ["Абая, 5", "https://www.google.com/maps/search/?api=1&query=Алматы, Абая, 5"],
    ["+7 701 555 66 77", "tel:+77015556677"],
  ]);
  // Сведений нет — нет и пустых строк: во второй карточке на 3 строки меньше.
  const lines = [...document.querySelectorAll(".prospect-card")].map(
    (card) => card.querySelectorAll("p").length,
  );
  expect(lines[0] - lines[1]).toBe(3);
});

test("«Открыть диалог» у компании видит только тот, кто пишет клиентам", async () => {
  const { default: Prospects } = await import("./sections/Prospects");
  reads["/prospects/setup"] = {
    criteria: [{ id: 1, name: "К", version: 1, rules: null, count: 1 }],
    ...{ channels: [], can_manage: true, can_touch: false, reasons: [], name_mark: "{название}" },
  };
  const talked = { ...company, state: "touched", dialog_id: 7 };
  // У второй рядом стоит «Отклонить»: строка кнопок остаётся и без диалога.
  const fresh = { ...company, id: 2, dialog_id: 7 };
  reads["/prospects/criteria/1/items"] = { items: [talked, fresh], total: 2 };
  const label = () =>
    [...document.querySelectorAll("button")].find((b) => b.textContent === t.prospects.openChat);
  const write = vi.fn();
  await show(createElement(OpenDialog, { value: write }, createElement(Prospects)), "");
  await act(async () => label()!.click());
  expect(write).toHaveBeenCalledWith(7);
  // Директор компании видит, а раздела «Сообщения» у него нет.
  await show(createElement(OpenDialog, { value: null }, createElement(Prospects)), "");
  expect(document.querySelectorAll(".prospect-card")).toHaveLength(2);
  expect(document.body.textContent).toContain(t.prospects.reject);
  expect(label()).toBeUndefined();
});

test("ссылка и номер в заявке с сайта открываются", async () => {
  const { default: Site } = await import("./sections/Site");
  reads["/site"] = {
    ...{ url: "https://a.kz", key_set: true, price_type_id: null, price_types: [], problems: [] },
    draft: { layout: "palette", contacts: {}, company: {}, texts: {}, cats: [], products: [] },
    ...{ unpublished: [], draft_at: null, draft_by: "", draft_by_agent: false, version: null },
    ...{ versions: [], pushed_at: null, push_error: "", leads_at: null, leads_error: "" },
    ...{ can_publish: true, can_settings: true, photos: [] },
    schema: { layouts: ["palette"], contacts: [], company: [], texts: [] },
  };
  const comment = "Как здесь: https://shop.example/a, звоните 8 702 555 66 77";
  const lead = {
    ...{ id: 1, at: "2026-12-24T07:00:00Z", company: "Кафе", name: "", phone: "+77015556677" },
    ...{ items: [], comment, problem: "", client: "Кафе", client_id: 3, deal_id: 5 },
  };
  reads["/site/leads"] = [
    lead,
    { ...lead, id: 2, comment: "", phone: "255-66-77", problem: "bad_phone" },
    { ...lead, id: 3, comment: "", problem: "bad_phone", client: "", client_id: null },
  ];
  const me = { actions: [], menu: [] } as unknown as Me;
  await show(createElement(Site as React.FunctionComponent<{ me: Me }>, { me }), "leads");
  expect(document.querySelector(".site-asks .muted:not(small)")!.textContent).toBe(comment);
  expect(links(".site-asks p.muted")).toEqual([
    ["https://shop.example/a", "https://shop.example/a"],
    ["8 702 555 66 77", "tel:+77025556677"],
  ]);
  // Номер с ошибкой не прячет карточку: она есть и открывается (D-294).
  const rows = [...document.querySelectorAll(".site-asks li")];
  expect(rows.map((row) => row.querySelector(".site-bad")?.textContent)).toEqual([
    undefined,
    t.site.leadBadPhone,
    t.site.leadNoCard,
  ]);
  expect(rows.map((row) => Boolean(row.querySelector(".client-name")))).toEqual([
    true,
    true,
    false,
  ]);
});
