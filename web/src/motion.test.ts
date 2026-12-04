import { afterEach, describe, expect, it, vi } from "vitest";
import { exitMs, playLeave } from "./motion";

describe("движение: уход копии (D-150)", () => {
  afterEach(() => {
    vi.useRealTimers();
    document.body.innerHTML = "";
  });

  it("длительность ухода берётся из токена --exit", () => {
    expect(exitMs("150ms")).toBe(150);
    expect(exitMs(" 0.2s ")).toBe(200);
    expect(exitMs("")).toBe(150);
  });

  it("копия меню встаёт на прежнее место, недоступна и удаляется после ухода", () => {
    vi.useFakeTimers();
    const menu = document.createElement("div");
    menu.className = "flyout";
    menu.id = "menu";
    menu.innerHTML = "<button>Пункт</button>";
    playLeave(menu, new DOMRect(10, 20, 200, 80));
    const ghost = document.body.querySelector<HTMLElement>(".flyout.leaving");
    expect(ghost).not.toBeNull();
    expect(ghost?.style.position).toBe("fixed");
    expect([ghost?.style.left, ghost?.style.top, ghost?.style.width]).toEqual([
      "10px",
      "20px",
      "200px",
    ]);
    expect(ghost?.getAttribute("aria-hidden")).toBe("true");
    expect(ghost?.id).toBe("");
    vi.advanceTimersByTime(1000);
    expect(document.body.querySelector(".leaving")).toBeNull();
  });

  it("без места на экране и при «меньше движения» копии нет", () => {
    playLeave(document.createElement("div"), null);
    expect(document.body.children.length).toBe(0);
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    playLeave(document.createElement("div"), new DOMRect(0, 0, 10, 10));
    expect(document.body.children.length).toBe(0);
    vi.unstubAllGlobals();
  });
});
