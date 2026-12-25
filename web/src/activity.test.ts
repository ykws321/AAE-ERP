import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { REFUSED_EVERY, TOUCH_EVERY, watchActivity } from "./activity";
import { fetchMe, REFUSED, SESSION_END, touchSession } from "./api";

vi.mock("./api", () => ({
  SESSION_END: "aae-session-end",
  REFUSED: "aae-refused",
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

  it("tells the rights to a person who works without a pause", async () => {
    for (let minute = 1; minute <= 3; minute += 1) {
      await vi.advanceTimersByTimeAsync(TOUCH_EVERY);
      seen.mockClear();
      window.dispatchEvent(new Event("pointerdown"));
      await vi.advanceTimersByTimeAsync(0);
      expect(seen).toHaveBeenCalledTimes(1);
    }
  });

  it("asks for the rights right after a refusal, once for a burst", async () => {
    const refuse = async () => {
      window.dispatchEvent(new Event(REFUSED));
      await vi.advanceTimersByTimeAsync(0);
    };
    await refuse();
    await refuse();
    expect(seen).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(REFUSED_EVERY);
    await refuse();
    expect(seen).toHaveBeenCalledTimes(2);
    expect(touch).not.toHaveBeenCalled(); // отказ сам сессию не продлевает
  });

  it("stops listening after the exit", () => {
    stop();
    window.dispatchEvent(new Event(REFUSED));
    expect(me).not.toHaveBeenCalled();
    vi.advanceTimersByTime(TOUCH_EVERY * 2);
    window.dispatchEvent(new Event("pointerdown"));
    expect(touch).not.toHaveBeenCalled();
  });
});
