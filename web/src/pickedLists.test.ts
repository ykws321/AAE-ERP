// @vitest-environment jsdom
// Список, который собирают в окне нажатиями (D-351, T62, круг 124): замены товара, образцы, цены
// в диалоге. Крестик, Esc и клик мимо окна теряли его молча: окно считало только набранный текст.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { ReactElement } from "react";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { setAsker } from "./ask";
import { t } from "./strings";
import { forgetTyped } from "./typed";
import type { Product, ProductRef } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ref = (id: number, name: string): ProductRef => ({ id, code: `P-${id}`, name, unit: "кг" });
const salt = ref(2, "Соль");
const sugar = ref(3, "Сахар");
const glaze = { ...ref(1, "Глазурь"), substitutes: [salt] } as Product;

const posts: [string, unknown][] = [];
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () => Promise.resolve([salt, sugar]),
  postJson: (path: string, body: unknown) => {
    posts.push([path, body]);
    return Promise.resolve([sugar]);
  },
}));

const files = import.meta.glob("./**/*.tsx", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

let root: Root;
const ask = vi.fn(() => false);
const closed = vi.fn();
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
  setAsker(async () => ask());
  ask.mockClear();
  closed.mockClear();
  posts.length = 0;
  forgetTyped();
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const show = (body: ReactElement) => act(async () => root.render(body));
const wait = (ms: number) => act(async () => new Promise((done) => setTimeout(done, ms)));
const button = (name: string) =>
  [...document.querySelectorAll<HTMLButtonElement>("button")].find((item) =>
    [item.getAttribute("aria-label"), item.textContent?.trim()].includes(name),
  )!;
const press = (name: string) => act(async () => button(name).click());
const cross = () =>
  act(async () => document.querySelector<HTMLElement>(".modal-head button:last-of-type")!.click());
const find = async (text: string) => {
  const box = document.querySelector<HTMLInputElement>('input[type="search"]')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(box, text);
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await wait(400);
};

test("замены: собранный список спрашивает, в запись уходит и то, что окно видело", async () => {
  const { SubstitutesWindow } = await import("./sections/Demand");
  const window = (product = glaze) =>
    createElement(SubstitutesWindow, { product, onClose: closed, onSaved: closed });
  await show(window());
  await cross();
  expect(ask).not.toHaveBeenCalled(); // ничего не меняли
  expect(closed).toHaveBeenCalledTimes(1);

  await show(createElement("div"));
  await show(window());
  await press(t.demand.remove("Соль"));
  await find("Сахар");
  await press(t.demand.add("Сахар"));
  await cross();
  expect(ask).toHaveBeenCalledTimes(1);
  expect(closed).toHaveBeenCalledTimes(1);
  // Пришёл свежий товар, коллега добавил рис: окно его не видело и в «было» не пишет.
  const fresh = { ...glaze, substitutes: [salt, ref(4, "Рис")] } as Product;
  await show(window(fresh));
  await press(t.demand.saveList);
  expect(posts).toEqual([["/api/v1/products/1/substitutes", { ids: [3], was: [2] }]]);
});

test("образцы: строка без набранного текста тоже держит окно", async () => {
  const { SampleForm } = await import("./sections/Samples");
  await show(createElement(SampleForm, { dealId: 5, onClose: closed }));
  await find("Соль");
  await act(async () =>
    document.querySelector<HTMLButtonElement>(".product-picks button")!.click(),
  );
  await cross();
  expect(ask).toHaveBeenCalledTimes(1);
  expect(closed).not.toHaveBeenCalled();
});

// Окна, где список не жалко: причина рядом.
const QUICK: Record<string, string> = {
  "ClientForm.tsx ClientForm": "номера набирают в полях",
  "ForwardWindow.tsx ForwardWindow": "до 5 диалогов из 1 списка",
  "LibraryWindow.tsx LibraryWindow": "файлы 1 сообщения",
  "Pairs.tsx Pairs": "ответ записан сразу",
  "TransferWindow.tsx TransferWindow": "отметки 1 списка",
};

test("окно, где собирают список записей, говорит, что он не сохранён", () => {
  const seen: string[] = [];
  const silent: string[] = [];
  for (const [path, text] of Object.entries(files)) {
    for (const part of text.split(/^(?=(?:export default |export )?(?:async )?function )/m)) {
      const name = /function (\w+)/.exec(part)?.[1];
      if (!name || !part.includes("<Modal")) continue;
      const states = [...part.matchAll(/const \[(\w+), (set\w+)\] = useState/g)];
      const built = states.some(([, value, set]) =>
        new RegExp(
          `${set}\\(\\s*(?:\\(?\\w+\\)? =>[^;]*)?\\[\\s*\\.\\.\\.|${set}\\(${value}\\.filter`,
        ).test(part),
      );
      if (!built) continue;
      const window = `${path.split("/").pop()} ${name}`;
      seen.push(window);
      if (!/\sunsaved=/.test(part) && !(window in QUICK)) silent.push(window);
    }
  }
  expect(silent).toEqual([]);
  // Искатель видит окна с разной записью: «добавить», «убрать», «переключить».
  for (const window of ["Demand.tsx SubstitutesWindow", "PriceWindow.tsx PriceWindow"])
    expect(seen).toContain(window);
  expect(seen.length).toBeGreaterThan(10);
  expect(Object.keys(QUICK).filter((window) => !seen.includes(window))).toEqual([]);
});
