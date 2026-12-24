// @vitest-environment jsdom
// Ссылка в другое представление того же раздела (T62, круг 78): экран открывался с середины,
// а «Назад» пропускал прошлое место.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";
import App from "./App";
import type { Me } from "./api";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () =>
    Promise.resolve({
      ...{ id: 1, email: "a@example.kz", role: "", menu: ["console"], actions: [] },
    } as unknown as Me),
  getJson: (url: string) => {
    if (url.endsWith("/summary/state"))
      return Promise.resolve({
        ...{ on: false, channel_id: null, channels: [], people: [], metrics: ["leads"], max: 5 },
        ...{ recipients: [], sample: { head: "Сводка", lines: { leads: "Лиды: 3" }, foot: "" } },
      });
    if (url.endsWith("/telegram/state"))
      return Promise.resolve({ on: false, token_set: false, bot_name: "", links: [] });
    return new Promise(() => undefined);
  },
}));

const settle = (ms = 40) => act(() => new Promise((done) => setTimeout(done, ms)));
const shell = () => document.querySelector(".shell")!;

test("ссылка открывает представление с начала, «Назад» возвращает к той же строке", async () => {
  Element.prototype.scrollIntoView = () => undefined;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  window.history.pushState(null, "", "/#/console/summary");
  const root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () => root.render(createElement(App)));
  await settle();
  expect(document.querySelector(".summary-sample")!.textContent).toContain("Лиды: 3");
  shell().scrollTop = 400;
  const label = t.shell.openPlace(t.console.keys);
  const link = [...document.querySelectorAll("button")].find((item) => item.textContent === label)!;
  await act(async () => link.click());
  await settle();
  expect(window.location.hash).toBe("#/console/keys");
  expect(shell().scrollTop).toBe(0);
  await act(async () => window.history.back());
  await settle(100);
  expect(window.location.hash).toBe("#/console/summary");
  expect(shell().scrollTop).toBe(400);
  await act(async () => root.unmount());
  vi.unstubAllGlobals();
});
