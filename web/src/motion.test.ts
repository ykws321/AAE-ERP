import { afterEach, describe, expect, it, vi } from "vitest";
import { exitMs, playLeave, unseen } from "./motion";
import appCss from "./App.css?raw";
import sectionsCss from "./sections.css?raw";

// Меню «Ещё» стоит внутри окна и меряет место от экрана. Появление с «both» оставляло окну
// transform, и меню уезжало за его край: «Отменить заказ» нельзя было нажать (T62, круг 36).
describe("движение: появление ничего не оставляет", () => {
  const css = appCss + sectionsCss;
  // Появление описывает только начало (from). Уход описывает конец (to) и держит его до снятия.
  const entrances = [...css.matchAll(/@keyframes ([\w-]+) \{\s*(from|to) \{/g)]
    .filter(([, , first]) => first === "from")
    .map(([, name]) => name);

  it("каждое появление идёт с backwards", () => {
    expect(entrances).toEqual(expect.arrayContaining(["modal-in", "sheet-in", "page-in"]));
    const rules = [...css.matchAll(/animation:\s*([\w-]+) ([^;]+);/g)].filter(([, name]) =>
      entrances.includes(name),
    );
    expect(rules.length).toBeGreaterThanOrEqual(entrances.length);
    expect(rules.filter(([, , rest]) => /\b(both|forwards)\b/.test(rest))).toEqual([]);
  });
});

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

describe("ожидание ответа (T62, круг 22)", () => {
  const box = (inside: string) => {
    const dialog = document.createElement("dialog");
    dialog.innerHTML = `<div class="modal-body">${inside}</div>`;
    return dialog;
  };

  it("окно, которое ещё не показалось, уходит без копии; показанное — с ней", () => {
    const waiting = box('<p class="muted loading">Загрузка…</p>');
    expect(unseen(waiting, 200)).toBe(true);
    expect(unseen(waiting, 900)).toBe(false);
    expect(unseen(box("<p>Карточка</p>"), 200)).toBe(false);
    // Ждёт часть карточки, а не окно: само окно человек уже видит.
    expect(unseen(box('<section><p class="muted loading">Загрузка…</p></section>'), 200)).toBe(
      false,
    );
  });

  it("каждая строка «Загрузка…» ждёт перед показом", () => {
    const files = import.meta.glob<string>(["./sections/*.tsx", "./App.tsx", "./ui.tsx"], {
      query: "?raw",
      import: "default",
      eager: true,
    });
    const lines = Object.values(files).flatMap((text) => [
      ...text.matchAll(/<p className="([^"]*)">\{t\.loading\}<\/p>/g),
    ]);
    // Общая строка чтения стоит в ui.tsx 1 раз, экраны зовут её через Reading.
    const calls = Object.values(files).join("").split("<Reading ").length - 1;
    expect(lines.length + calls).toBeGreaterThan(50);
    expect(lines.filter(([, name]) => !name.split(" ").includes("loading"))).toEqual([]);
  });
});
