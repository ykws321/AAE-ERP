// Движение интерфейса (D-150). Появление задаёт CSS (анимация при первом показе).
// Уход: React убирает узел сразу, поэтому уходит его копия с классом «leaving».
import { useLayoutEffect, useRef } from "react";
import type { RefObject } from "react";

// Снятие раньше этого срока — не уход, а повторный монтаж StrictMode или мгновенная замена.
const MIN_LIFE_MS = 120;

function reduced(): boolean {
  return Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
}

// Длительность ухода из токена --exit (theme.css). Нет токена — 150 мс.
export function exitMs(raw: string): number {
  const value = raw.trim();
  const number = Number.parseFloat(value);
  if (!Number.isFinite(number)) return 150;
  return value.endsWith("ms") ? number : number * 1000;
}

// Окно, которое ждало ответ и ещё не показалось: уходить с экрана нечему.
export function unseen(node: HTMLElement, age: number): boolean {
  if (!node.querySelector(":scope > .modal-body > .loading")) return false;
  const token = getComputedStyle(document.documentElement).getPropertyValue("--wait");
  return age < (token.trim() ? exitMs(token) : 300);
}

// Копия узла уходит с экрана анимацией и удаляется. Окно (dialog) уходит из верхнего слоя
// вместе со своим затемнением; другой узел встаёт на прежнее место экрана (rect).
export function playLeave(node: HTMLElement, rect: DOMRect | null): void {
  if (reduced()) return;
  let ghost: HTMLElement;
  if (node instanceof HTMLDialogElement) {
    // Окно уходит слоем popover: он поверх всего и с затемнением, но не блокирует страницу,
    // как модальное окно: клик сразу после закрытия доходит до цели.
    ghost = document.createElement("div");
    if (typeof ghost.showPopover !== "function") return;
    ghost.className = node.className;
    ghost.innerHTML = node.innerHTML;
    ghost.setAttribute("popover", "manual");
  } else {
    ghost = node.cloneNode(true) as HTMLElement;
    ghost.removeAttribute("id");
  }
  ghost.classList.add("leaving");
  ghost.setAttribute("aria-hidden", "true");
  ghost.inert = true;
  if (ghost.hasAttribute("popover")) {
    ghost.style.pointerEvents = "none";
    document.body.append(ghost);
    ghost.showPopover();
  } else {
    if (!rect || rect.width === 0) return;
    Object.assign(ghost.style, {
      position: "fixed",
      left: `${rect.left}px`,
      top: `${rect.top}px`,
      right: "auto",
      bottom: "auto",
      width: `${rect.width}px`,
      height: `${rect.height}px`,
      margin: "0",
      zIndex: "60",
      pointerEvents: "none",
    });
    document.body.append(ghost);
  }
  let finished = false;
  const done = () => {
    if (finished) return;
    finished = true;
    ghost.remove();
  };
  ghost.addEventListener("animationend", done, { once: true });
  const token = getComputedStyle(document.documentElement).getPropertyValue("--exit");
  window.setTimeout(done, exitMs(token) + 80);
}

// Узел уходит анимацией, когда open меняется с true на false или узел снимают с экрана.
export function useLeave<T extends HTMLElement>(ref: RefObject<T | null>, open = true): void {
  const rect = useRef<DOMRect | null>(null);
  useLayoutEffect(() => {
    if (!open) return;
    const node = ref.current;
    if (!node) return;
    const born = performance.now();
    rect.current = node.getBoundingClientRect();
    return () => {
      const age = performance.now() - born;
      if (age < MIN_LIFE_MS || unseen(node, age)) return;
      // Узел ещё на странице (снятие компонента) — берём место сейчас: меню могло встать
      // на место после появления. Узел уже снят (open стал false) — место из момента появления.
      playLeave(node, node.isConnected ? node.getBoundingClientRect() : rect.current);
    };
  }, [open, ref]);
}
