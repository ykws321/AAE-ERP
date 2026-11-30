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
