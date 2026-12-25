import { useEffect, useRef } from "react";
import type { RefObject } from "react";

// Меню с клавиатуры (T62, круг 107): 1 правило для всех меню. Фокус идёт на первый пункт. Esc
// закрывает только меню и возвращает фокус на его кнопку. Tab с последнего пункта и Shift+Tab с
// первого тоже закрывают: меню стоит в конце страницы, и Tab уводил из него за край экрана, а
// открытое меню потом забирало Esc у окна.
// Обработчики ставятся 1 раз на открытие: лента чата обновляется сама, и фокус не прыгает.
export function useMenuKeys(
  box: RefObject<HTMLElement | null>,
  anchor: () => HTMLElement | null | undefined,
  onClose: () => void,
  open = true,
) {
  const now = useRef({ anchor, onClose });
  useEffect(() => {
    now.current = { anchor, onClose };
  });
  useEffect(() => {
    if (!open) return;
    const items = () => [
      ...(box.current?.querySelectorAll<HTMLElement>("a[href], button:not(:disabled)") ?? []),
    ];
    items()[0]?.focus();
    function key(event: KeyboardEvent) {
      const at = document.activeElement;
      const edge = event.shiftKey ? items()[0] : items().at(-1);
      const leaves = event.key === "Tab" && at === edge;
      if (event.key !== "Escape" && !leaves) return;
      // Tab идёт дальше сам: от кнопки меню к следующему месту экрана.
      if (event.key === "Escape" || event.shiftKey) event.preventDefault();
      // Человек уже печатает в поле, а смайлы открыты: курсор остаётся в поле.
      const inside = !at || at === document.body || box.current?.contains(at);
      const back = inside ? now.current.anchor() : null;
      now.current.onClose();
      back?.focus();
    }
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [box, open]);
}
