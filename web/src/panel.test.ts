import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, test, vi } from "vitest";
import { profileStart, rememberProfile, useProfile } from "./panel";
import sectionsCss from "./sections.css?raw";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function memory() {
  const data = new Map<string, string>();
  return {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
  };
}

test("компьютер: карточка открыта, пока человек её не закрыл", () => {
  const store = memory();
  expect(profileStart(store, true)).toBe(true);
  rememberProfile(store, false);
  expect(profileStart(store, true)).toBe(false);
  rememberProfile(store, true);
  expect(profileStart(store, true)).toBe(true);
});

test("телефон: карточка закрыта при входе, даже если на компьютере она открыта", () => {
  const store = memory();
  rememberProfile(store, true);
  expect(profileStart(store, false)).toBe(false);
});

test("хранилище с ошибкой: карточка открыта, запись не роняет экран", () => {
  const broken = {
    getItem: () => {
      throw new Error("denied");
    },
    setItem: () => {
      throw new Error("denied");
    },
  };
  expect(profileStart(broken, true)).toBe(true);
  expect(() => rememberProfile(broken, false)).not.toThrow();
  expect(profileStart(null, true)).toBe(true);
});

describe("карточка в окне", () => {
  // Окно браузера с настоящей шириной: правило читается из запроса, а не подставляется ответом.
  let width = 0;
  const changes = new Set<() => void>();
  const wide = (rule: string) => {
    const least = /^\(min-width: (\d+)px\)$/.exec(rule);
    if (!least) throw new Error(`правило без нижней ширины: ${rule}`);
    return width >= Number(least[1]);
  };
  function resize(next: number) {
    width = next;
    changes.forEach((change) => change());
  }

  let shown = false;
  let pick: (open: boolean) => void = () => {};
  function Probe() {
    [shown, pick] = useProfile();
    return null;
  }
  async function enter(at: number) {
    width = at;
    vi.stubGlobal("matchMedia", (rule: string) => ({
      get matches() {
        return wide(rule);
      },
      addEventListener: (_: string, change: () => void) => changes.add(change),
      removeEventListener: (_: string, change: () => void) => changes.delete(change),
    }));
    const root = createRoot(document.body.appendChild(document.createElement("div")));
    await act(async () => root.render(createElement(Probe)));
    return () => act(async () => root.unmount());
  }

  afterEach(() => {
    vi.unstubAllGlobals();
    window.localStorage.clear();
    document.body.innerHTML = "";
    changes.clear();
  });

  test("поверх ленты сама не открывается, рядом с лентой открыта", async () => {
    for (const [at, open] of [
      [390, false],
      [1100, false],
      [1279, false],
      [1280, true],
      [1440, true],
    ] as const) {
      const leave = await enter(at);
      expect([at, shown]).toEqual([at, open]);
      await leave();
    }
  });

  test("закрыли поверх ленты: на широком окне карточка по-прежнему открыта", async () => {
    let leave = await enter(1100);
    await act(async () => pick(true));
    expect(shown).toBe(true);
    await act(async () => pick(false));
    expect(shown).toBe(false);
    await leave();
    leave = await enter(1440);
    expect(shown).toBe(true);
    await act(async () => pick(false));
    await leave();
    leave = await enter(1440);
    expect(shown).toBe(false);
    await leave();
  });

  test("окно сузили: карточка не ложится на ленту, расширили — вернулась", async () => {
    const leave = await enter(1440);
    await act(async () => resize(1200));
    expect(shown).toBe(false);
    await act(async () => resize(1440));
    expect(shown).toBe(true);
    await leave();
  });

  test("стили кладут карточку поверх ленты до той же ширины", () => {
    const over = sectionsCss.indexOf(".chat.with-profile .client-panel {\n    position: absolute;");
    expect(over).toBeGreaterThan(0);
    const rule = sectionsCss.slice(sectionsCss.lastIndexOf("@media", over), over).split("{")[0];
    expect(rule.trim()).toBe("@media (min-width: 861px) and (max-width: 1279px)");
  });

  // Телефон боком (круг 103): поиск, отборы и плашки занимали всю колонку, строк диалогов видно
  // не было. Прокручивается вся колонка, и её части не сжимаются друг под друга.
  test("телефон боком: прокручивается вся колонка диалогов", () => {
    const wide = "@media (max-height: 480px) and (orientation: landscape) {\n  .chat-list {";
    const at = sectionsCss.indexOf(wide);
    expect(at).toBeGreaterThan(0);
    const block = sectionsCss.slice(at, sectionsCss.indexOf("\n}\n", at));
    expect(block).toMatch(/\.chat-list \{\s*overflow-y: auto;/);
    expect(block).toMatch(/\.chat-list > \* \{\s*flex: none;/);
    expect(block).toMatch(/\.chat-list \.chat-rows \{\s*overflow: visible;/);
    // Общее правило списка стоит раньше: иначе оно вернуло бы свою прокрутку.
    expect(sectionsCss.indexOf("\n.chat-rows {")).toBeLessThan(at);
  });
});
