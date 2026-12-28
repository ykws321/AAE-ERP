// @vitest-environment jsdom
// Обучение при первом входе (T103, D-381).
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Tour from "./Tour";
import {
  cardPlace,
  CHAPTERS,
  ended,
  findTarget,
  guideState,
  guideSteps,
  minutes,
  startAt,
  TARGETS,
} from "./guide";
import type { GuideStep } from "./guide";
import { guideText, t } from "./strings";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;
const every = Object.keys(t.menu);
const all = ["deals.work", "orders.work", "prices.send"];
const roles = Object.keys(t.roles);
const keys = (steps: GuideStep[]) => steps.map((step) => step.key);
const words = (key: string, role = "manager", phone = false) =>
  guideText(key, { phone, name: "Асель", role, steps: 21, minutes: 4 });

describe("шаги обучения", () => {
  it("говорят только о разделах и кнопках этого человека, в порядке его меню", () => {
    const seller = guideSteps("start", {
      menu: ["my_day", "chat", "orders"],
      actions: all,
      role: "manager",
    });
    expect(keys(seller)).toEqual([
      "hello",
      "menu",
      "my_day",
      "lead",
      "chat",
      "orders",
      "order_new",
      "find",
      "account",
      "finish",
    ]);
    const accountant = guideSteps("start", {
      menu: ["my_day", "orders", "payments"],
      actions: [],
      role: "manager",
    });
    expect(keys(accountant)).toEqual([
      "hello",
      "menu",
      "my_day",
      "orders",
      "payments",
      "find",
      "account",
      "finish",
    ]);
    const cashier = { menu: ["payments", "audit"], actions: [], role: "cashier" };
    expect(keys(guideSteps("start", cashier)), "искать кассиру нечего").not.toContain("find");
    const boss = { menu: ["my_day"], actions: all, role: "director" };
    expect(keys(guideSteps("start", boss)), "на экране директора кнопки нет").not.toContain("lead");
    const menu = ["stock", "claims"];
    for (const step of guideSteps("start", { menu, actions: all, role: "manager" }))
      expect(step.section === undefined || menu.includes(step.section), step.key).toBe(true);
    expect(keys(guideSteps("client", { menu: [], actions: [], role: "manager" }))).toEqual([
      "card",
    ]);
  });

  it("у каждого раздела меню есть шаг, у каждого шага — свои слова для каждой роли", () => {
    const start = guideSteps("start", { menu: every, actions: all, role: "manager" });
    expect(every.filter((code) => !start.some((step) => step.section === code))).toEqual([]);
    const steps = CHAPTERS.flatMap((chapter) =>
      guideSteps(chapter, { menu: every, actions: all, role: "manager" }),
    );
    expect(steps.length).toBeGreaterThan(30);
    for (const { key } of steps)
      for (const role of roles)
        for (const phone of [false, true]) {
          const text = words(key, role, phone);
          expect(text.title, key).not.toBe(key);
          expect(text.text.length, key).toBeGreaterThan(30);
          expect(text.text.length, `${key}: шаг читают за 10 секунд`).toBeLessThan(230);
        }
  });

  it("показывают на места, которые есть в разметке", () => {
    const files = import.meta.glob("./**/*.tsx", { query: "?raw", import: "default", eager: true });
    const code = Object.values(files).join("\n");
    expect(Object.keys(files).length).toBeGreaterThan(60);
    const used = CHAPTERS.flatMap((c) =>
      guideSteps(c, { menu: every, actions: all, role: "manager" }),
    ).map((s) => s.target);
    expect(Object.keys(TARGETS).filter((name) => !used.includes(name))).toEqual([]);
    for (const query of Object.values(TARGETS).flat())
      for (const [, name] of query.matchAll(/\.([a-z-]+)/g))
        expect(new RegExp(`["\\s\`]${name}["\\s\`]`).test(code), `класса ${name} нет`).toBe(true);
  });

  it("продолжаются с шага, на котором человек встал", () => {
    const steps = guideSteps("start", { menu: ["my_day", "chat"], actions: [], role: "manager" });
    expect(steps[startAt(steps, "chat")].key).toBe("chat");
    expect(startAt(steps, "campaigns")).toBe(0);
    expect(startAt(steps, undefined)).toBe(0);
    expect([ended("done"), ended("skipped"), ended("chat"), ended(undefined)]).toEqual([
      true,
      true,
      false,
      false,
    ]);
    expect([minutes(2), minutes(21)]).toEqual([1, 4]);
    const { states, going, none } = t.guide;
    expect(["done", "skipped", "orders", "", "constructor", "__proto__"].map(guideState)).toEqual([
      states.done,
      states.skipped,
      going,
      none,
      going,
      going,
    ]);
  });
});

describe("карточка шага", () => {
  const card = { width: 380, height: 240 };
  it("целиком на экране и не закрывает место, если рядом есть куда встать", () => {
    let beside = 0;
    for (const screen of [
      { width: 360, height: 640 },
      { width: 390, height: 844 },
      { width: 1366, height: 768 },
    ])
      for (let left = 0; left < screen.width; left += 60)
        for (let top = 0; top < screen.height; top += 60)
          for (const [width, height] of [
            [80, 40],
            [240, 400],
            [screen.width, 60],
            [screen.width, screen.height],
          ]) {
            const size = { ...card, width: Math.min(380, screen.width - 24) };
            const spot = {
              left,
              top,
              width: Math.min(width, screen.width - left),
              height: Math.min(height, screen.height - top),
            };
            const at = cardPlace(spot, size, screen);
            expect(at.left).toBeGreaterThanOrEqual(12);
            expect(at.top).toBeGreaterThanOrEqual(12);
            expect(at.left + size.width).toBeLessThanOrEqual(screen.width - 12);
            expect(at.top + size.height).toBeLessThanOrEqual(screen.height - 12);
            const room =
              spot.top - 26 >= size.height ||
              screen.height - spot.top - spot.height - 26 >= size.height ||
              spot.left - 26 >= size.width ||
              screen.width - spot.left - spot.width - 26 >= size.width;
            const apart =
              at.left >= spot.left + spot.width ||
              at.left + size.width <= spot.left ||
              at.top >= spot.top + spot.height ||
              at.top + size.height <= spot.top;
            if (room) {
              beside += 1;
              expect(apart, JSON.stringify({ screen, spot, at })).toBe(true);
            }
          }
    expect(beside).toBeGreaterThan(300);
    expect(cardPlace(null, card, { width: 1366, height: 768 })).toEqual({ left: 493, top: 264 });
  });

  it("берёт первое видимое место: скрытое меню телефона на компьютере не считается", () => {
    document.body.innerHTML =
      '<nav class="tabbar"></nav><aside class="rail"><nav class="nav"></nav></aside>';
    const box = (width: number) => () => ({ width, height: width }) as DOMRect;
    const [phone, rail] = [document.querySelector(".tabbar")!, document.querySelector(".nav")!];
    rail.getBoundingClientRect = box(0);
    phone.getBoundingClientRect = box(300);
    expect(findTarget("menu")).toBe(phone);
    rail.getBoundingClientRect = box(80);
    expect(findTarget("menu")).toBe(rail);
    expect(findTarget(undefined)).toBe(null);
  });
});

describe("ход обучения", () => {
  let root: Root;
  const calls: string[] = [];
  const steps: GuideStep[] = [
    { key: "hello" },
    { key: "chat", section: "chat" },
    { key: "finish" },
  ];
  const button = (name: string) =>
    [...document.querySelectorAll<HTMLButtonElement>(".guide button")].find(
      (one) => one.textContent === name || one.getAttribute("aria-label") === name,
    );
  const press = (name: string) => act(() => button(name)!.click());
  const key = (name: string) =>
    act(() => {
      document
        .querySelector(".guide")!
        .dispatchEvent(
          new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true }),
        );
    });
  const title = () => document.querySelector(".guide h2")!.textContent;

  const show = () =>
    act(() =>
      root.render(
        createElement(Tour, {
          chapter: "start",
          steps: steps.map((step) => ({ ...step })),
          first: 0,
          name: "Асель",
          role: "manager",
          onStep: (step) => calls.push(step.key),
          onEnd: (state) => calls.push(state),
          onPause: () => calls.push("pause"),
        }),
      ),
    );

  beforeEach(() => {
    vi.stubGlobal("matchMedia", () => ({
      matches: false,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
    HTMLDialogElement.prototype.showModal = function (this: HTMLDialogElement) {
      this.open = true;
    };
    document.body.innerHTML = "<div id=root></div>";
    calls.length = 0;
    root = createRoot(document.getElementById("root")!);
    show();
  });
  afterEach(() => {
    act(() => root.unmount());
    vi.unstubAllGlobals();
  });

  it("«Далее» и «Назад» ведут по шагам, последний шаг кончает обучение", () => {
    expect(title()).toBe("Здравствуйте, Асель!");
    expect(button(t.guide.back)).toBe(undefined);
    press("Начать");
    expect(title()).toBe(words("chat").title);
    press(t.guide.back);
    key("ArrowRight");
    key("ArrowRight");
    expect(title()).toBe(words("finish").title);
    expect(button(t.guide.skip)).toBe(undefined);
    press(t.guide.finish);
    expect(calls).toEqual(["hello", "chat", "hello", "chat", "finish", "done"]);
  });

  it("первая карточка встаёт по своему размеру: место считают в открытом окне", () => {
    act(() => root.unmount());
    const size = (value: number) => ({
      configurable: true,
      get(this: HTMLElement) {
        return this.closest("dialog")?.open ? value : 0;
      },
    });
    Object.defineProperty(HTMLElement.prototype, "offsetWidth", size(300));
    Object.defineProperty(HTMLElement.prototype, "offsetHeight", size(200));
    root = createRoot(document.getElementById("root")!);
    show();
    const { left, top } = document.querySelector<HTMLElement>(".guide-card")!.style;
    expect([left, top]).toEqual([
      `${(window.innerWidth - 300) / 2}px`,
      `${(window.innerHeight - 200) / 2}px`,
    ]);
    Reflect.deleteProperty(HTMLElement.prototype, "offsetWidth");
    Reflect.deleteProperty(HTMLElement.prototype, "offsetHeight");
  });

  it("новый ответ сервера не открывает тот же шаг снова: шаг записывался без остановки", () => {
    press("Начать");
    show();
    show();
    expect(calls).toEqual(["hello", "chat"]);
  });

  it("«Пропустить» кончает обучение, крестик и Esc оставляют его на потом", () => {
    press(t.guide.skip);
    press(t.guide.pause);
    key("Escape");
    expect(calls).toEqual(["hello", "skipped", "pause", "pause"]);
  });
});
