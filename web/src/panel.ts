import { useCallback, useState } from "react";
import { browserStore } from "./browser";
import { useMedia } from "./hooks";

// Карточка клиента справа в «Сообщениях» (S62): открыта или закрыта при входе в диалог.
// Широкое окно: карточка стоит рядом с лентой и открыта, пока человек сам её не закрыл.
// Уже: карточка ложится на ленту и закрывает ответ, поэтому открывает её только человек (T62).
const KEY = "aae.chat.profile";
// То же число в sections.css: до 1279 px карточка выезжает поверх ленты.
export const BESIDE = "(min-width: 1280px)";

export function profileStart(store: Pick<Storage, "getItem"> | null, beside: boolean): boolean {
  if (!beside) return false;
  try {
    return store?.getItem(KEY) !== "0";
  } catch {
    // Браузер без хранилища (частный режим): карточка открыта.
    return true;
  }
}

export function rememberProfile(store: Pick<Storage, "setItem"> | null, open: boolean): void {
  try {
    store?.setItem(KEY, open ? "1" : "0");
  } catch {
    // Хранилище недоступно: выбор живёт до перезагрузки страницы.
  }
}

export function useProfile(): [boolean, (open: boolean) => void] {
  const beside = useMedia(BESIDE);
  const [was, setWas] = useState(beside);
  const [open, setOpen] = useState(() => profileStart(browserStore(), beside));
  // Окно сузили или расширили: карточка не остаётся лежать на ленте.
  if (was !== beside) {
    setWas(beside);
    setOpen(profileStart(browserStore(), beside));
  }
  const pick = useCallback(
    (next: boolean) => {
      setOpen(next);
      // Карточку поверх ленты закрывают, чтобы ответить: это не выбор для широкого окна.
      if (beside) rememberProfile(browserStore(), next);
    },
    [beside],
  );
  return [open, pick];
}
