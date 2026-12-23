import type { Room } from "./actions";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ApiError, getJson } from "./api";
import { errorText } from "./strings";

// Значение, которое меняется через паузу после последнего ввода.
export function useDebounced<T>(value: T, delay = 300): T {
  const [late, setLate] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setLate(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return late;
}

export function problemText(problem: unknown): string {
  return errorText(problem instanceof ApiError ? problem.code : "server_error");
}

// Повтор чтения по кнопке: ошибка уходит сразу, again в зависимостях эффекта читает заново.
export function useAgain(setError: (text: string) => void): [number, () => void] {
  const [again, setAgain] = useState(0);
  const retry = () => {
    setError("");
    setAgain((value) => value + 1);
  };
  return [again, retry];
}

// Поиск в форме начинается со 2-го знака: 1 буква подходит почти всему каталогу.
const SEARCH_FROM = 2;
export type Searched<Row> = {
  rows: Row[];
  busy: boolean;
  done: boolean;
  error: string;
  retry: () => void;
};

// Подбор товара или клиента в форме. Прошлые строки стоят, пока идёт новый ответ; ответ старого
// запроса не учитывается. key — условия поиска, кроме текста: их смена ищет заново.
export function useSearch<Row>(
  text: string,
  load: (query: string) => Promise<Row[]>,
  key = "",
): Searched<Row> {
  const wanted = text.trim();
  const late = useDebounced(wanted);
  const on = wanted.length >= SEARCH_FROM;
  const query = on && late === wanted ? late : "";
  const [turn, setTurn] = useState(0);
  const mark = `${query}|${key}|${turn}`;
  const [state, setState] = useState<{ mark: string; rows: Row[]; error: string }>(NO_ANSWER);
  const loader = useRef(load);

  useEffect(() => {
    loader.current = load;
  });

  useEffect(() => {
    if (!query) return;
    let active = true;
    loader
      .current(query)
      .then((rows) => active && setState({ mark, rows, error: "" }))
      .catch((problem) => active && setState({ mark, rows: [], error: problemText(problem) }));
    return () => {
      active = false;
    };
  }, [query, mark]);

  // Пустое поле забывает прошлый ответ: новый поиск не начинается с чужих строк.
  if (!on && state.mark) setState(NO_ANSWER);
  const done = Boolean(query) && state.mark === mark;
  return {
    rows: on ? state.rows : [],
    busy: on && !done,
    done,
    error: done ? state.error : "",
    retry: () => setTurn((value) => value + 1),
  };
}
const NO_ANSWER = { mark: "", rows: [], error: "" };

// Сколько строк просит список (T62). «Показать ещё» просит больше, новый поиск или вид начинает
// заново. Список читается целиком: после действия в окне он обновляется весь, а не 1-я страница.
// LIST_MAX — предел сервера.
const LIST_STEP = 50;
export const LIST_MAX = 500;
export function useSize(key: string): [size: number, more: () => void] {
  const [asked, setAsked] = useState({ key, size: LIST_STEP });
  const size = asked.key === key ? asked.size : LIST_STEP;
  return [size, () => setAsked({ key, size: size + LIST_STEP })];
}

type Page<Item> = { total: number; items: Item[] };
type Loaded<Item, Data> = { key: string; data: Data | null; items: Item[]; error: string };

// Читает список с начала до того места, до которого человек его раскрыл.
async function readUpTo<Item, Data extends Page<Item>>(
  load: (offset: number) => Promise<Data>,
  count: number,
): Promise<{ data: Data; items: Item[] }> {
  const data = await load(0);
  let items: Item[] = data.items;
  while (items.length < count && items.length < data.total) {
    const page = await load(items.length);
    if (page.items.length === 0) break;
    items = [...items, ...page.items];
  }
  return { data, items };
}

// Список со страницами. Смена ключа начинает список заново. turn и reload читают его ещё раз
// на том же месте: прежние строки стоят, пока идёт ответ, раскрытые страницы не сворачиваются.
// Ответ старого запроса не учитывается: человек уже изменил поиск.
export function useList<Item, Data extends Page<Item>>(
  load: (offset: number) => Promise<Data>,
  key: string,
  turn = 0,
) {
  const [round, setRound] = useState(0);
  const [state, setState] = useState<Loaded<Item, Data> | null>(null);
  const [adding, setAdding] = useState(false);
  const held = useRef<Loaded<Item, Data> | null>(null);
  const ticket = useRef(0);
  const reading = useRef<Promise<void>>(Promise.resolve());
  const loader = useRef(load);

  useEffect(() => {
    loader.current = load;
  });

  const put = (next: Loaded<Item, Data>) => {
    held.current = next;
    setState(next);
  };

  useEffect(() => {
    const mine = ++ticket.current;
    const before = held.current?.key === key ? held.current : null;
    reading.current = readUpTo<Item, Data>(loader.current, before?.items.length ?? 0)
      .then(({ data, items }) => {
        if (mine === ticket.current) put({ key, data, items, error: "" });
      })
      .catch((problem: unknown) => {
        if (mine !== ticket.current) return;
        put({ data: null, items: [], ...before, key, error: problemText(problem) });
      });
  }, [key, round, turn]);

  async function more() {
    const seen = ticket.current;
    setAdding(true);
    // Список как раз перечитывается: следующая страница встаёт после свежих строк.
    await reading.current;
    const from = held.current;
    if (seen === ticket.current && from) {
      const mine = ++ticket.current;
      try {
        const page = await loader.current(from.items.length);
        if (mine === ticket.current)
          put({ key: from.key, data: page, items: [...from.items, ...page.items], error: "" });
      } catch (problem) {
        if (mine === ticket.current) put({ ...from, error: problemText(problem) });
      }
    }
    setAdding(false);
  }

  const fresh = state?.key === key ? state : null;
  return {
    data: fresh?.data ?? null,
    items: fresh?.items ?? [],
    error: fresh?.error ?? "",
    busy: !fresh || adding,
    more: () => void more(),
    reload: () => setRound((value) => value + 1),
  };
}

// Экран очереди узнаёт о новом сам (D-211): раз в минуту, при возврате во вкладку и когда
// появилась сеть. Открыто окно или человек печатает — экран под рукой не меняется.
export const PULSE_MS = 60_000;
export function usePulse(refresh: () => void) {
  const latest = useRef(refresh);
  useEffect(() => {
    latest.current = refresh;
  });
  useEffect(() => {
    let last = Date.now();
    const beat = () => {
      if (document.hidden || !navigator.onLine || handsBusy()) return;
      last = Date.now();
      latest.current();
    };
    const shown = () => {
      if (Date.now() - last >= PULSE_MS) beat();
    };
    const timer = window.setInterval(beat, PULSE_MS);
    document.addEventListener("visibilitychange", shown);
    window.addEventListener("online", beat);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", shown);
      window.removeEventListener("online", beat);
    };
  }, []);
}

// Число непрочитанных диалогов для меню (T66). Меню не двигает строки под рукой, поэтому число
// читается и при открытом окне, и в спрятанной вкладке: там его показывает имя вкладки.
// Раздел «Сообщения» открыт — он читает список чаще и сообщает число сам: on = false.
export const UNREAD_MS = 30_000;
export function useUnread(on: boolean, has: boolean): [number, (count: number) => void] {
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (!on || !has) return;
    let active = true;
    const load = () => {
      if (!navigator.onLine) return;
      getJson<{ dialogs: number }>("/api/v1/chat/unread")
        .then((data) => active && setCount(data.dialogs))
        .catch(() => undefined); // нет связи — стоит последнее число, раздел скажет об ошибке сам
    };
    const shown = () => document.hidden || load();
    load();
    const timer = window.setInterval(load, UNREAD_MS);
    document.addEventListener("visibilitychange", shown);
    window.addEventListener("online", load);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", shown);
      window.removeEventListener("online", load);
    };
  }, [on, has]);
  return [count, setCount];
}

// Поле поиска не в счёт: запрос тот же, строки обновятся под ним.
function handsBusy(): boolean {
  if (document.querySelector("dialog[open]")) return true;
  const at = document.activeElement;
  return Boolean(at?.matches('textarea, input:not([type="search"], [type="checkbox"])'));
}

// Телефон — та же граница, что в стилях: 860 px. Поворот экрана меняет ответ сразу.
const PHONE = "(max-width: 860px)";

// Ряд с прокруткой (капсулы, шаги, этапы) показывает выбранный элемент посередине: видно, что
// справа и слева есть ещё. Прокручивается только ряд, экран стоит на месте.
export function usePickedInView<T extends HTMLElement>(mark: unknown) {
  const row = useRef<T>(null);
  useEffect(() => {
    const box = row.current;
    const item = box?.querySelector<HTMLElement>('[aria-pressed="true"], [aria-current="step"]');
    if (!box || !item) return;
    const [a, b] = [box.getBoundingClientRect(), item.getBoundingClientRect()];
    box.scrollLeft += b.left - a.left - (a.width - b.width) / 2;
  }, [mark]);
  return row;
}

// Невысокое окно: колонка разделов прокручивается, и открытый раздел стоял за её краем (T62, круг
// 49). Запас у края — тень и часть соседнего пункта: видно, что список идёт дальше. Полоса сверху
// меняет высоту колонки, поэтому место проверяем и при смене размера.
const LIST_EDGE = 24;
const CURRENT = '[aria-current="page"], [aria-current="true"], [aria-pressed="true"]';
export function useCurrentInView<T extends HTMLElement>(mark: unknown, fit?: (box: T) => void) {
  const list = useRef<T>(null);
  useLayoutEffect(() => {
    const box = list.current;
    if (!box) return;
    const show = () => {
      fit?.(box);
      const item = box.querySelector<HTMLElement>(CURRENT);
      if (!item) return;
      const [a, b] = [box.getBoundingClientRect(), item.getBoundingClientRect()];
      // На телефоне открытый диалог закрывает список: спрятанный список не двигаем.
      if (!a.height) return;
      if (b.top < a.top + LIST_EDGE) box.scrollTop -= a.top + LIST_EDGE - b.top;
      else if (b.bottom > a.bottom - LIST_EDGE) box.scrollTop += b.bottom - a.bottom + LIST_EDGE;
    };
    show();
    if (typeof ResizeObserver === "undefined") return;
    const size = new ResizeObserver(show);
    size.observe(box);
    return () => size.disconnect();
  }, [mark, fit]);
  return list;
}

// Имена разделов стоят, пока все разделы входят по высоте (T62, круг 50). Мерить надо с именами:
// без них входит почти всегда.
export function fitNames(box: HTMLElement) {
  box.removeAttribute("data-tight");
  box.toggleAttribute("data-tight", box.scrollHeight > box.clientHeight);
}

// Лента диалога остаётся у последнего сообщения (T62, круг 49). Черновик агента, полоса «Проверка
// оплат» и длинный ответ сжимали её снизу, фото росло после загрузки — и вопрос клиента уходил за
// край. Человек читает выше — лента стоит на месте.
const END_GAP = 40;
export function useStaysAtEnd<T extends HTMLElement>(mark: unknown) {
  const list = useRef<T>(null);
  const atEnd = useRef(true);
  useEffect(() => {
    const box = list.current;
    if (!box) return;
    // Прокрутка вместе со сменой размера — не человек: место решит смена размера ниже.
    let seen = "";
    const size = () => `${box.clientHeight}:${box.scrollHeight}`;
    const note = () => {
      if (size() !== seen) return;
      atEnd.current = box.scrollHeight - box.scrollTop - box.clientHeight < END_GAP;
    };
    box.addEventListener("scroll", note, { passive: true });
    const watch =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(() => {
            seen = size();
            if (atEnd.current) box.scrollTop = box.scrollHeight;
          });
    watch?.observe(box);
    for (const row of box.children) watch?.observe(row);
    return () => {
      box.removeEventListener("scroll", note);
      watch?.disconnect();
    };
  }, [mark]);
  return list;
}

// Строка раскрылась под кнопкой: у нижнего края экрана новое уходило под меню, и казалось, что
// нажатие не сработало (T62). Место под верхнюю строку и меню держит scroll-padding каркаса.
export function useReveal<T extends HTMLElement>(open: unknown) {
  const box = useRef<T>(null);
  useEffect(() => {
    if (open || open === 0) box.current?.scrollIntoView?.({ block: "nearest" });
  }, [open]);
  return box;
}

export function useMedia(rule: string): boolean {
  const [fits, setFits] = useState(() => window.matchMedia?.(rule).matches ?? false);
  useEffect(() => {
    const query = window.matchMedia?.(rule);
    if (!query) return;
    const change = () => setFits(query.matches);
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, [rule]);
  return fits;
}

export function usePhone(): boolean {
  return useMedia(PHONE);
}

// Сколько места ряду действий окна: телефон, узкое окно компьютера, широкое (T62).
export function useRoom(): Room {
  const phone = usePhone();
  const narrow = useMedia("(max-width: 1179px)");
  return phone ? "phone" : narrow ? "narrow" : "wide";
}
