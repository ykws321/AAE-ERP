// Новая версия CRM (T62, D-218). Вкладку и приложение на телефоне не закрывают днями, а CRM
// обновляется: старый экран работает с новым сервером и показывает старые ошибки.
// Вкладка сверяет имена файлов сборки в главной странице со своими. Полоса предлагает обновить,
// а смена раздела, вход и блокировка обновляют сами: в этот миг на экране нечего терять.
import { useCallback, useEffect, useState } from "react";
import { typedAnywhere } from "./typed";

export const FRESH_MS = 300_000;
// Возврат во вкладку спрашивает чаще: телефон спал, и таймер стоял.
const SHOWN_MS = 60_000;
const TRIED = "aae-build-tried";

// Файлы сборки названы по содержимому: другое имя — другая версия.
export const buildOf = (html: string): string =>
  [...new Set(html.match(/\/assets\/[\w.-]+\.(?:js|css)/g) ?? [])].sort().join(" ");

// Версия на сервере. Пустая строка — не узнали: нет связи, CRM перезапускается, чужая страница.
async function serverBuild(): Promise<string> {
  try {
    const answer = await fetch("/", { cache: "no-store" });
    return answer.ok ? buildOf(await answer.text()) : "";
  } catch {
    return "";
  }
}

// За этой версией вкладка уже ходила и осталась старой: второй раз не ходит, иначе кружит.
function tried(build: string): boolean {
  try {
    return window.sessionStorage.getItem(TRIED) === build;
  } catch {
    return false;
  }
}

// Пока сервер отвечал, человек открыл окно или начал печатать: экран под рукой не меняется.
function started(): boolean {
  if (document.querySelector("dialog[open]")) return true;
  const at = document.activeElement;
  return (at instanceof HTMLInputElement || at instanceof HTMLTextAreaElement) && at.value !== "";
}

export function reload(build: string): void {
  try {
    window.sessionStorage.setItem(TRIED, build);
  } catch {
    // Хранилище закрыто: полоса встанет снова, решит человек.
  }
  window.location.reload();
}

// newer — версия, до которой вкладка отстала; "" — вкладка свежая. renew обновляет сам, если на
// экране нечего терять и сервер отвечает прямо сейчас.
export function useFresh(): { newer: string; renew: () => void } {
  const [mine] = useState(() => buildOf(document.head.innerHTML));
  const [newer, setNewer] = useState("");
  useEffect(() => {
    if (!mine) return; // сборки нет: разработка и тесты
    let last = Date.now();
    let active = true;
    const look = () => {
      if (!navigator.onLine) return;
      last = Date.now();
      void serverBuild().then((build) => {
        if (active && build) setNewer(build === mine || tried(build) ? "" : build);
      });
    };
    const shown = () => {
      if (!document.hidden && Date.now() - last >= SHOWN_MS) look();
    };
    const timer = window.setInterval(look, FRESH_MS);
    document.addEventListener("visibilitychange", shown);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", shown);
    };
  }, [mine]);
  const renew = useCallback(() => {
    if (!newer) return;
    void serverBuild().then((build) => {
      if (build && build !== mine && !typedAnywhere() && !started()) reload(build);
    });
  }, [mine, newer]);
  return { newer, renew };
}
