import type { Room } from "./actions";
import { useEffect, useRef, useState } from "react";
import { ApiError } from "./api";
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

type Page<Item> = { total: number; items: Item[] };
type Loaded<Item, Data> = { mark: string; data: Data | null; items: Item[]; error: string };

// Список со страницами. Смена ключа начинает список заново.
// Ответ старого запроса не учитывается: человек уже изменил поиск.
export function useList<Item, Data extends Page<Item>>(
  load: (offset: number) => Promise<Data>,
  key: string,
) {
  const [round, setRound] = useState(0);
  const [state, setState] = useState<Loaded<Item, Data>>({
    mark: "",
    data: null,
    items: [],
    error: "",
  });
  const [adding, setAdding] = useState(false);
  const turn = useRef(0);
  const loader = useRef(load);
  const mark = `${round}|${key}`;

  useEffect(() => {
    loader.current = load;
  });

  useEffect(() => {
    const mine = ++turn.current;
    loader
      .current(0)
      .then((data) => {
        if (mine === turn.current) setState({ mark, data, items: data.items, error: "" });
      })
      .catch((problem: unknown) => {
        if (mine === turn.current)
          setState({ mark, data: null, items: [], error: problemText(problem) });
      });
  }, [mark]);

  function more() {
    const mine = ++turn.current;
    setAdding(true);
    loader
      .current(state.items.length)
      .then((data) => {
        if (mine === turn.current)
          setState({ mark, data, items: [...state.items, ...data.items], error: "" });
      })
      .catch((problem: unknown) => {
        if (mine === turn.current) setState({ ...state, error: problemText(problem) });
      })
      .finally(() => setAdding(false));
  }

  const fresh = state.mark === mark;
  return {
    data: fresh ? state.data : null,
    items: fresh ? state.items : [],
    error: fresh ? state.error : "",
    busy: !fresh || adding,
    more,
    reload: () => setRound((value) => value + 1),
  };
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
