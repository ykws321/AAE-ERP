import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TOUCH_EVERY, watchActivity } from "./activity";
import { fetchMe, SESSION_END, touchSession } from "./api";

vi.mock("./api", () => ({
  SESSION_END: "aae-session-end",
  fetchMe: vi.fn<() => Promise<unknown>>(),
  touchSession: vi.fn<() => Promise<void>>(),
}));

const touch = vi.mocked(touchSession);
const me = vi.mocked(fetchMe);
let stop: () => void;
const seen = vi.fn<(me: unknown) => void>();
const ended = vi.fn<(kind: string) => void>();
const onEnd = (event: Event) => ended((event as CustomEvent<string>).detail);

beforeEach(() => {
  vi.useFakeTimers();
  touch.mockReset().mockResolvedValue(undefined);
  me.mockReset().mockResolvedValue({ email: "a@b.kz" } as never);
  ended.mockReset();
  seen.mockReset();
  window.addEventListener(SESSION_END, onEnd);
  stop = watchActivity(seen);
});

afterEach(() => {
  stop();
  window.removeEventListener(SESSION_END, onEnd);
  vi.useRealTimers();
});

describe("watchActivity", () => {
  it("prolongs the session on a real action, at most once a minute", () => {
    window.dispatchEvent(new Event("pointerdown"));
    expect(touch).not.toHaveBeenCalled(); // вход только что был
    vi.advanceTimersByTime(TOUCH_EVERY);
    window.dispatchEvent(new Event("keydown"));
    window.dispatchEvent(new Event("pointerdown"));
    expect(touch).toHaveBeenCalledTimes(1);
  });

  it("does not prolong the session while nobody works", async () => {
    await vi.advanceTimersByTimeAsync(TOUCH_EVERY * 300);
    expect(touch).not.toHaveBeenCalled();
    expect(me).toHaveBeenCalled(); // только спрашивает сервер, открыт ли экран
    expect(seen).toHaveBeenLastCalledWith({ email: "a@b.kz" }); // и кто вошёл
    expect(ended).not.toHaveBeenCalled();
  });

  it("closes the screen when the server has locked the session", async () => {
    me.mockResolvedValue("locked");
    await vi.advanceTimersByTimeAsync(TOUCH_EVERY);
    expect(ended).toHaveBeenCalledWith("locked");
  });

  it("closes the screen when an action finds the session locked", async () => {
    vi.advanceTimersByTime(TOUCH_EVERY - 1);
    me.mockResolvedValue("anonymous");
    touch.mockRejectedValue(new Error("423"));
    vi.setSystemTime(Date.now() + TOUCH_EVERY);
    window.dispatchEvent(new Event("pointerdown"));
    await vi.advanceTimersByTimeAsync(0);
    expect(ended).toHaveBeenCalledWith("anonymous");
  });

  it("stops listening after the exit", () => {
    stop();
    vi.advanceTimersByTime(TOUCH_EVERY * 2);
    window.dispatchEvent(new Event("pointerdown"));
    expect(touch).not.toHaveBeenCalled();
  });
});
