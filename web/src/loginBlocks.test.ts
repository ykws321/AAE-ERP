// @vitest-environment jsdom
// «Попытки входа» в консоли (T62, круг 138, D-362): блок адреса на 15 минут не был виден, и
// снять его было нечем.
import { act, createElement } from "react";
import type { ComponentType } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import type { LoginAlert } from "./types";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const posts = vi.hoisted(() => [] as unknown[][]);
const now = vi.hoisted(() => ({ items: [] as unknown[] }));
const answer = () => ({ items: now.items, limit: 20, window: 60, hours: 24 });
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: (path: string) =>
    path.endsWith("/console/logins") ? Promise.resolve(answer()) : new Promise(() => undefined),
  postJson: (...call: unknown[]) => {
    posts.push(call);
    now.items = now.items.map((row) => ({ ...(row as object), locked: false, held: false }));
    return Promise.resolve(answer());
  },
}));

let root: Root;
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const row = (email: string, more: Partial<LoginAlert>) => ({
  ...{ email, failures: 5, addresses: 1, last_at: "2026-12-26T06:13:00Z", locked: false },
  ...more,
});
const line = (email: string) =>
  [...document.querySelectorAll(".keys li")].find((item) => item.textContent!.includes(email))!;

test("оба блока видны, и кнопка снимает любой", async () => {
  now.items = [
    row("pochta@example.kz", { locked: true, held: true }),
    row("adres@example.kz", { held: true }),
    row("tiho@example.kz", { held: false }),
    row("staryi-server@example.kz", {}), // прежний ответ сервера без нового поля
  ];
  const screen = (await import("./sections/Console")).default as ComponentType<object>;
  root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () =>
    root.render(createElement(screen, { me: { menu: ["console"] } } as object)),
  );

  const seen = (email: string) => {
    const badge = line(email).querySelector(".badge")!;
    return [
      badge.textContent,
      badge.classList.contains("bad"),
      !!line(email).querySelector("button"),
    ];
  };
  expect(seen("pochta@example.kz")).toEqual([t.console.loginLocked, true, true]);
  expect(seen("adres@example.kz")).toEqual([t.console.loginHeld, true, true]);
  expect(seen("tiho@example.kz")).toEqual([t.console.loginOpen, false, false]);
  expect(seen("staryi-server@example.kz")).toEqual([t.console.loginOpen, false, false]);

  await act(async () => line("adres@example.kz").querySelector("button")!.click());
  expect(posts).toEqual([["/api/v1/console/logins/unlock", { email: "adres@example.kz" }]]);
  expect(seen("adres@example.kz")).toEqual([t.console.loginOpen, false, false]);
});
