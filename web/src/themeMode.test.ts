// Тема экрана (D-153): public/theme.js ставит data-theme до отрисовки и помнит выбор человека.
// Тест запускает сам файл в jsdom: тема системы — подставной matchMedia.
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import boot from "../public/theme.js?raw";
import { setThemeMode, themeMode } from "./themeMode";

type Listener = () => void;

function system(dark: boolean) {
  const listeners: Listener[] = [];
  const query = {
    matches: dark,
    addEventListener: (_: string, listener: Listener) => listeners.push(listener),
  };
  window.matchMedia = (() => query) as unknown as typeof window.matchMedia;
  return {
    change(next: boolean) {
      query.matches = next;
      for (const listener of listeners) listener();
    },
  };
}

function start() {
  new Function(boot)();
}

function metas() {
  return [...document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]')].map((meta) =>
    meta.getAttribute("media"),
  );
}

const theme = () => document.documentElement.dataset.theme;

beforeEach(() => {
  document.head.innerHTML =
    '<meta name="theme-color" content="#f4f6f3" media="(prefers-color-scheme: light)">' +
    '<meta name="theme-color" content="#161718" media="(prefers-color-scheme: dark)">';
  delete document.documentElement.dataset.theme;
  window.localStorage.clear();
  delete window.aaeTheme;
});

afterEach(() => {
  window.localStorage.clear();
});

describe("тема экрана", () => {
  test("без выбора тема следует за системой", () => {
    system(true);
    start();
    expect(theme()).toBe("dark");
    expect(themeMode()).toBe("system");
    expect(metas()).toEqual(["not all", "all"]);
  });

  test("выбор человека сильнее системы и переживает перезагрузку", () => {
    system(false);
    start();
    setThemeMode("dark");
    expect(theme()).toBe("dark");
    expect(window.localStorage.getItem("aae-theme")).toBe("dark");
    expect(metas()).toEqual(["not all", "all"]);
    delete document.documentElement.dataset.theme;
    start();
    expect(theme()).toBe("dark");
    expect(themeMode()).toBe("dark");
  });

  test("выбор «Системная» стирает сохранённую тему и снова слушает систему", () => {
    const os = system(false);
    start();
    setThemeMode("light");
    os.change(true);
    expect(theme()).toBe("light");
    setThemeMode("system");
    expect(window.localStorage.getItem("aae-theme")).toBeNull();
    expect(theme()).toBe("dark");
    os.change(false);
    expect(theme()).toBe("light");
    expect(metas()).toEqual(["all", "not all"]);
  });

  test("чужое значение в хранилище — тема системы", () => {
    system(true);
    window.localStorage.setItem("aae-theme", "blue");
    start();
    expect(themeMode()).toBe("system");
    expect(theme()).toBe("dark");
  });

  test("браузер без matchMedia открывает светлую тему", () => {
    window.matchMedia = undefined as unknown as typeof window.matchMedia;
    start();
    expect(theme()).toBe("light");
  });

  test("до загрузки theme.js профиль видит системную тему", () => {
    expect(themeMode()).toBe("system");
    expect(() => setThemeMode("dark")).not.toThrow();
  });
});
