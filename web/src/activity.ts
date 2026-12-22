// Продление сессии (S95). Сессию продлевает человек: нажатие, клавиша, прокрутка колесом.
// Фоновое обновление экрана её не продлевает, иначе открытая вкладка не закрылась бы никогда.
import { fetchMe, SESSION_END, touchSession } from "./api";
import type { SessionEnd } from "./api";

export const TOUCH_EVERY = 60_000; // чаще сервер не беспокоим
export const CHECK_EVERY = 60_000;
const EVENTS = ["pointerdown", "keydown", "wheel"] as const;

export function watchActivity(): () => void {
  let touched = Date.now();
  const act = () => {
    if (Date.now() - touched < TOUCH_EVERY) return;
    const before = touched;
    touched = Date.now();
    // Нет связи — следующее действие попробует снова. Закрытую сессию покажет проверка ниже.
    touchSession().catch(() => {
      touched = before;
      void check();
    });
  };
  const check = async () => {
    // Свежее действие — проверять нечего.
    if (Date.now() - touched < CHECK_EVERY) return;
    const me = await fetchMe().catch(() => null);
    if (me === "locked" || me === "anonymous") {
      window.dispatchEvent(new CustomEvent<SessionEnd>(SESSION_END, { detail: me }));
    }
  };
  // Компьютер проснулся или вкладку открыли снова: проверка сразу, не через минуту.
  const shown = () => {
    if (document.visibilityState === "visible") void check();
  };
  for (const name of EVENTS) window.addEventListener(name, act, { passive: true });
  document.addEventListener("visibilitychange", shown);
  const timer = window.setInterval(() => void check(), CHECK_EVERY);
  return () => {
    for (const name of EVENTS) window.removeEventListener(name, act);
    document.removeEventListener("visibilitychange", shown);
    window.clearInterval(timer);
  };
}
