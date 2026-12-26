import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getJson } from "./api";
import { learnClock, now } from "./clock";
import { formatMoment, today } from "./format";
import { holdNote } from "./orders";
import type { Order } from "./types";

const files = import.meta.glob("./**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
});

// Верное время — 26.12.2026 10:00 по Алматы. Часы устройства ушли.
const TRUE = Date.UTC(2026, 11, 26, 5, 0, 0);
const HOUR = 3_600_000;
const header = (moment = TRUE) => new Date(moment).toUTCString();
const device = (gap: number) => vi.setSystemTime(TRUE + gap);

beforeEach(() => {
  vi.useFakeTimers();
  device(0);
  learnClock(header(), Date.now());
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("часы устройства идут неверно (T62, круг 133)", () => {
  it.each([24 * HOUR, -24 * HOUR, -HOUR, 400 * 24 * HOUR])("день и год — по серверу: %d", (gap) => {
    device(gap);
    learnClock(header(), Date.now());
    expect(now().getTime()).toBe(TRUE);
    expect(today()).toBe("2026-12-26");
    expect(formatMoment("2026-12-20T05:00:00Z")).toBe("20.12\u00a010:00");
    // Часы идут дальше сами, до следующего ответа.
    vi.setSystemTime(TRUE + gap + 15 * HOUR);
    expect(today()).toBe("2026-12-27");
  });

  it("срок резерва не прошёл, хотя устройство живёт завтрашним днём", () => {
    const order = {
      actions: ["extend"],
      reserve_released: false,
      reserved_until: "2026-12-26T12:00:00Z",
      packed_at: "2026-12-25T05:00:00Z",
      paid_at: null,
    } as unknown as Order;
    device(24 * HOUR);
    expect(holdNote(order)).not.toBe(""); // CRM ещё не знает часов сервера
    learnClock(header(), Date.now());
    expect(holdNote(order)).toBe("");
  });

  it("каждый ответ сервера сверяет часы, и поправленные часы снова верны", async () => {
    device(24 * HOUR);
    const answer = () => new Response("{}", { headers: { Date: header() } });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => answer()),
    );
    await getJson("/api/v1/me");
    expect(today()).toBe("2026-12-26");
    device(0);
    await getJson("/api/v1/me");
    expect(now().getTime()).toBe(TRUE);
  });

  it("не верит заголовку без времени, долгому ответу и часам, переведённым в пути", () => {
    device(0);
    for (const [date, sent] of [
      [null, TRUE],
      ["вчера", TRUE],
      [header(TRUE - 9 * HOUR), TRUE - 11_000],
      [header(TRUE - 9 * HOUR), TRUE + 1],
    ] as const)
      learnClock(date, sent);
    expect(now().getTime()).toBe(TRUE);
    // Секунды в пути — не ошибка часов.
    learnClock(header(TRUE - 20_000), TRUE);
    expect(now().getTime()).toBe(TRUE);
    learnClock(header(TRUE - 9 * HOUR), TRUE - 9000);
    expect(now().getTime()).toBeLessThan(TRUE - 8 * HOUR);
  });

  it("экран берёт «сейчас» только из clock.ts: часы устройства — лишь для промежутков", () => {
    // Промежуток: сколько прошло с нажатия, с чтения, с ответа. Ошибка часов в нём сокращается.
    const SPANS = [
      "activity.ts", "api.ts", "clock.ts", "deals.ts", "fresh.ts", "hooks.ts", "place.ts",
      "sections/PayReminder.tsx",
    ]; // prettier-ignore
    const found = Object.entries(files)
      .filter(
        ([name, text]) =>
          !name.includes(".test.") && /new Date\(\)|Date\.now\(\)/.test(String(text)),
      )
      .map(([name]) => name.slice(2));
    expect(found.sort()).toEqual(SPANS.sort());
    expect(Object.keys(files).length).toBeGreaterThan(150);
  });
});
