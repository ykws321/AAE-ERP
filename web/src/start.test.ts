// @vitest-environment jsdom
// CRM не открылась (T62, круг 58). Вне офиса приложение на телефоне показывало ошибку браузера.
// Если страница пришла, а сервер молчал, экран просил «обновите страницу»: в приложении на телефоне
// такой кнопки нет.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import worker from "../public/sw.js?raw";
import App from "./App";
import type { Me } from "./api";
import { t } from "./strings";
import theme from "./theme.css?raw";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const server = vi.hoisted(() => ({ down: true, asked: 0 }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  fetchMe: () => {
    server.asked += 1;
    return server.down
      ? Promise.reject(new Error("нет связи"))
      : Promise.resolve({
          id: 1,
          email: "",
          role: "",
          menu: ["orders"],
          actions: [],
        } as unknown as Me);
  },
  getJson: () => new Promise(() => undefined),
}));

let root: Root;
const wait = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));
const said = () => document.querySelector(".error")?.textContent ?? "";
const start = async () => {
  await act(async () => root.render(createElement(App)));
  await wait();
};

beforeEach(() => {
  vi.useFakeTimers();
  Object.assign(server, { down: true, asked: 0 });
  Element.prototype.scrollIntoView = () => undefined;
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
});

test("сервер молчал при открытии: экран пробует сам и открывается", async () => {
  await start();
  expect(said()).toContain(t.loadError);
  await wait(14_000);
  expect(server.asked).toBe(1);
  await wait(1000);
  expect(server.asked).toBe(2);
  expect(said()).toContain(t.loadError); // строка стоит, экран не мигает
  server.down = false;
  await wait(15_000);
  expect(document.querySelector(".rail")).not.toBeNull();
  const asked = server.asked;
  for (let step = 0; step < 3; step += 1) await wait(15_000); // шагами: act копит смены состояния
  expect(server.asked).toBe(asked); // проба кончилась вместе с отказом
});

test("«Повторить» и вернувшаяся сеть пробуют сразу", async () => {
  await start();
  await act(async () => document.querySelector<HTMLButtonElement>(".error button")!.click());
  expect(server.asked).toBe(2);
  server.down = false;
  await act(async () => void window.dispatchEvent(new Event("online")));
  await wait();
  expect(document.querySelector(".rail")).not.toBeNull();
});

// Служебный файл браузера: выполняем его с подставным self.
type Heard = { request: { mode: string; url: string }; respondWith: (answer: unknown) => void };
function run(fetch: () => Promise<unknown>) {
  const on: Record<string, (event: Heard) => void> = {};
  const self = {
    addEventListener: (name: string, act: (event: Heard) => void) => (on[name] = act),
    skipWaiting: () => {},
    clients: { claim: () => {} },
  };
  new Function("self", "fetch", worker)(self, fetch);
  return (path: string, mode = "navigate") => {
    let answer: unknown = "мимо";
    on.fetch({
      request: { mode, url: `https://crm.example.kz${path}` },
      respondWith: (value) => (answer = value),
    });
    return answer as Promise<Response> | "мимо";
  };
}

test("нет связи: вместо ошибки браузера — страница про сеть офиса", async () => {
  const ask = run(() => Promise.reject(new Error("нет сети")));
  const answer = (await ask("/")) as Response;
  expect(answer.status).toBe(503);
  const text = await answer.text();
  expect(text).toContain("CRM открывается только в сети офиса");
  // 24.12 ПК с CRM спал 70 минут, а страница винила Wi-Fi: в офисе он был цел (T62, круг 149).
  expect(text).toContain("ПК, на\u00a0котором стоит CRM, выключен, спит или обновляется");
  expect(text).toContain("Повторить");
  expect(answer.headers.get("Content-Security-Policy")).toContain("default-src 'none'");
});

test("адрес молчит 12 секунд: страница встаёт сама; ответ CRM раньше — это CRM", async () => {
  let answer: (page: string) => void = () => {};
  const ask = run(() => new Promise((done) => (answer = done)));
  let got: unknown = null;
  void (ask("/") as Promise<Response>).then((value) => (got = value));
  await vi.advanceTimersByTimeAsync(11_900);
  expect(got).toBeNull();
  await vi.advanceTimersByTimeAsync(100);
  expect((got as Response).status).toBe(503);
  const quick = ask("/") as Promise<unknown>;
  answer("страница CRM");
  expect(await quick).toBe("страница CRM");
});

test("данные, файлы и консоль сервера идут мимо служебного файла", () => {
  const ask = run(() => Promise.reject(new Error("нет сети")));
  expect(ask("/", "cors")).toBe("мимо"); // сверка версии CRM (fresh.ts)
  for (const path of ["/api/v1/me", "/admin/", "/assets/index-a.js"])
    expect(ask(path)).toBe("мимо");
});

test("цвета страницы без связи — токены темы", () => {
  const dark = theme.slice(theme.indexOf(':root[data-theme="dark"]'));
  const [light, night] = [...worker.matchAll(/:root \{([^}]*)\}/g)].map((found) => found[1]);
  let seen = 0;
  for (const [mine, tokens] of [
    [light, theme],
    [night, dark],
  ])
    for (const [, name, value] of mine.matchAll(/(--[\w-]+): (#\w+);/g)) {
      seen += 1;
      expect(`${name} ${new RegExp(`${name}: (#\\w+);`).exec(tokens)?.[1]}`).toBe(
        `${name} ${value}`,
      );
    }
  expect(seen).toBe(12);
});
