import { expect, test } from "vitest";
import { profileStart, rememberProfile } from "./panel";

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
