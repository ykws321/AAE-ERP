// Продление сессии (S95). Сессию продлевает человек: нажатие, клавиша, прокрутка колесом.
// Фоновое обновление экрана её не продлевает, иначе открытая вкладка не закрылась бы никогда.
import { fetchMe, REFUSED, SESSION_END, touchSession } from "./api";
import type { Me, SessionEnd } from "./api";

export const TOUCH_EVERY = 60_000; // чаще сервер не беспокоим
export const CHECK_EVERY = 60_000;
export const REFUSED_EVERY = 10_000; // отказов подряд бывает много, а права меняют редко
const EVENTS = ["pointerdown", "keydown", "wheel"] as const;

// seen получает ответ «кто вошёл»: сессию браузера могла сменить другая вкладка (T62), а права —
// руководитель. Кто работает без пауз, узнаёт о правах вместе с продлением сессии.
export function watchActivity(seen: (me: Me) => void): () => void {
  let touched = Date.now();
  const act = () => {
    if (Date.now() - touched < TOUCH_EVERY) return;
    const before = touched;
    touched = Date.now();
    // Нет связи — следующее действие попробует снова. Закрытую сессию покажет проверка ниже.
    touchSession().then(look, () => {
      touched = before;
      void check();
    });
  };
  let asked = 0;
  const refused = () => {
    if (Date.now() - asked < REFUSED_EVERY) return;
    asked = Date.now();
    void look();
  };
  // Свежее действие — проверять нечего.
  const check = async () => {
    if (Date.now() - touched >= CHECK_EVERY) await look();
  };
  const look = async () => {
    const me = await fetchMe().catch(() => null);
    if (me === "locked" || me === "anonymous") {
      window.dispatchEvent(new CustomEvent<SessionEnd>(SESSION_END, { detail: me }));
    } else if (me) seen(me);
  };
  // Компьютер проснулся или вкладку открыли снова: проверка сразу, не через минуту.
  const shown = () => {
    if (document.visibilityState === "visible") void check();
  };
  for (const name of EVENTS) window.addEventListener(name, act, { passive: true });
  document.addEventListener("visibilitychange", shown);
  window.addEventListener(REFUSED, refused);
  const timer = window.setInterval(() => void check(), CHECK_EVERY);
  return () => {
    for (const name of EVENTS) window.removeEventListener(name, act);
    document.removeEventListener("visibilitychange", shown);
    window.removeEventListener(REFUSED, refused);
    window.clearInterval(timer);
  };
}
