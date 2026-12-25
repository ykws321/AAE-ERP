import type { Room } from "./actions";
import { useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { clearAlerts, keepAlerts } from "./alerts";
import { ApiError, getJson, isChanged } from "./api";
import type { Me } from "./api";
import { today } from "./format";
import { CardTurn } from "./nav";
import { seenValue, useSeen } from "./place";
import { errorText, t } from "./strings";
import { dropWork, keepWork, keptWork, typedNow } from "./typed";
import type { ProductRef } from "./types";
import type { Fault } from "./ui";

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
  if (!(problem instanceof ApiError)) return errorText("server_error");
  // «bad_stage» у заказа (409) — этап сменился под открытым окном, у сделки (422) — запрещён переход.
  const moved = problem.status === 409 && problem.code === "bad_stage";
  return errorText(moved ? "order_stage" : problem.code);
}

// Запись не открылась. Чужую и удалённую сервер не различает: слова говорят об обеих (T73).
export function cardFault(problem: unknown, notYours: string = t.errors.not_found): string {
  const code = problem instanceof ApiError ? problem.code : "";
  if (code === "forbidden") return t.cardLink.noAccess;
  return code === "not_found" ? notYours : problemText(problem);
}

// Ответ, который повтор не изменит: кнопка «Повторить» рядом с ним обещала бы другой.
const FINAL: string[] = [
  t.cardLink.noAccess,
  t.errors.not_found,
  t.errors.client_merged,
  t.orders.notYours,
  t.deals.notYours,
  t.claims.notYours,
];
export const isFinal = (text: string) => FINAL.includes(text);

// Отказы «этот шаг уже сделан»: пока окно стояло открытым, его сделал другой человек или другая
// вкладка (T62, D-213).
const STEP_GONE = [
  "already_packed",
  "bad_stage",
  "campaign_stage",
  "changed_elsewhere",
  "claim_stage",
  "deal_closed",
  "merge_undone",
  "onec_sale_exists",
  "sample_status",
  "task_closed",
];

// Свежее состояние для окна после такого отказа. null — отказ о другом, прочитать не вышло или в
// окне есть набранное: его не стираем, человек закроет окно сам.
export async function afterMove<T>(problem: unknown, read: () => Promise<T>): Promise<T | null> {
  const gone =
    problem instanceof ApiError && problem.status === 409 && STEP_GONE.includes(problem.code);
  if (!gone || typedNow()) return null;
  try {
    return await read();
  } catch {
    return null;
  }
}

// Почему окно показало свежую запись: шаг уже сделан или запись изменили под открытым окном (D-236).
export const freshText = (problem: unknown): string =>
  isChanged(problem) ? t.changedShown : t.stepGone;

// То же в списке: строку уже закрыл другой человек. Отказ стоит у строки, рядом — «Обновить
// список»: у приложения на телефоне нет кнопки обновления страницы.
const ROW_GONE = [
  "pair_closed",
  "pair_decided",
  "prospect_state",
  "purchase_closed",
  "task_closed",
  "waiting_closed",
];

export function refusal(at: string, problem: unknown): NonNullable<Fault> {
  const gone = problem instanceof ApiError && ROW_GONE.includes(problem.code);
  return { at, text: problemText(problem), gone };
}

// Повтор чтения по кнопке: ошибка уходит сразу, again в зависимостях эффекта читает заново.
// Текст формы на странице, а не в окне: ушёл в другой раздел и вернулся — набранное на месте
// (D-345). null — забыть набранное: записали или отменили.
export function useTypedText(name: string, saved: string): [string, (text: string | null) => void] {
  const [typed, setTyped] = useState<string | null>(() => keptWork<string>(name) ?? null);
  function put(text: string | null) {
    const next = text === saved ? null : text;
    setTyped(next);
    if (next === null) dropWork(name);
    else keepWork(name, next, true);
  }
  return [typed ?? saved, put];
}

export function useAgain(setError: (text: string) => void): [number, () => void] {
  const [again, setAgain] = useState(0);
  const retry = () => {
    setError("");
    setAgain((value) => value + 1);
  };
  return [again, retry];
}

// Карточку клиента открыли из окна и закрыли. В ней задали город или условия, а сделка и заказ
// под ней показывали прежнее (T62, круг 73): окно читает себя заново.
export function useCardClosed(read: () => void) {
  const turn = useContext(CardTurn);
  const seen = useRef(turn);
  useEffect(() => {
    if (seen.current === turn) return;
    seen.current = turn;
    read();
  });
}

// Сколько строк отдаёт подбор: заказ, прайс и кампания. Числа держит сервер (PICK_ROWS в модулях
// товаров и клиентов), равенство проверяет test_web_contract. few — подбор внутри формы.
export const PICK = { products: 20, clients: 8, few: 8 };

// Подбор товара в окне претензии, образца, листа ожидания, документа и сверки прайса. Свой адрес:
// каталог открывает раздел «Товары», а товар выбирают и там, где этого раздела нет (T62, круг 106).
export const pickProducts = (q: string) =>
  getJson<ProductRef[]>("/api/v1/products/pick", { q, limit: PICK.few });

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
  const name = `size|${key}`;
  const [asked, setAsked] = useState(() => ({ key, size: seenValue(name, LIST_STEP) }));
  const size = asked.key === key ? asked.size : LIST_STEP;
  useSeen(name, size);
  return [size, () => setAsked({ key, size: size + LIST_STEP })];
}

type Page<Item> = { total: number; items: Item[] };
// failed — не пришла следующая страница: это говорит и кнопка под последней строкой.
type Loaded<Item, Data> = {
  key: string;
  data: Data | null;
  items: Item[];
  error: string;
  failed?: boolean;
};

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

// Сколько вопросов осталось: ответы и возвраты после чтения списка меняют число сразу. Список
// прочитан заново — сервер уже посчитал их сам.
export function useLeft(data: { total: number } | null): [number, (by: number) => void] {
  const [shift, setShift] = useState({ data, by: 0 });
  const moved = shift.data === data ? shift.by : 0;
  return [Math.max((data?.total ?? 0) + moved, 0), (by) => setShift({ data, by: moved + by })];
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
    // «Назад» раскрывает столько же строк, сколько человек видел (D-252).
    const rows = before?.items.length ?? seenValue(`rows|${key}`, 0);
    reading.current = readUpTo<Item, Data>(loader.current, rows)
      .then(({ data, items }) => {
        if (mine === ticket.current) put({ key, data, items, error: "" });
      })
      .catch((problem: unknown) => {
        if (mine !== ticket.current) return;
        put({ data: null, items: [], ...before, key, error: problemText(problem), failed: false });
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
        // Строк стало меньше или больше: их закрыл или добавил другой человек или этот же экран.
        // Место следующей страницы сдвинулось: список пропускал строки или показывал 1 строку
        // дважды (T62, круг 64). Поэтому он читается заново до того же места и на страницу дальше.
        const next =
          page.total === from.data?.total
            ? { data: page, items: [...from.items, ...page.items] }
            : await readUpTo<Item, Data>(loader.current, from.items.length + 1);
        if (mine === ticket.current) put({ key: from.key, ...next, error: "" });
      } catch (problem) {
        if (mine === ticket.current) put({ ...from, error: problemText(problem), failed: true });
      }
    }
    setAdding(false);
  }

  const fresh = state?.key === key ? state : null;
  useSeen(`rows|${key}`, fresh?.items.length ?? 0);
  return {
    data: fresh?.data ?? null,
    items: fresh?.items ?? [],
    error: fresh?.error ?? "",
    failed: fresh?.failed ?? false,
    busy: !fresh || adding,
    more: () => void more(),
    reload: () => setRound((value) => value + 1),
  };
}

// Экран очереди узнаёт о новом сам (D-211): раз в минуту, при возврате во вкладку и когда
// появилась сеть. Открыто окно или человек печатает — экран под рукой не меняется. Закрыли запись,
// открытую поверх раздела (заказ по ссылке, карточка клиента), — строка в списке уже другая (T73).
export const PULSE_MS = 60_000;
// Отчёт считается дольше очереди и нужен реже: раз в 10 минут.
export const SLOW_PULSE_MS = 600_000;
const free = () => !document.hidden && navigator.onLine && !handsBusy();
export function usePulse(refresh: () => void, every = PULSE_MS) {
  const latest = useRef(refresh);
  useEffect(() => {
    latest.current = refresh;
  });
  useCardClosed(() => {
    if (every === PULSE_MS && free()) latest.current();
  });
  useEffect(() => {
    let last = Date.now();
    const beat = () => {
      if (!free()) return;
      last = Date.now();
      latest.current();
    };
    const shown = () => {
      if (Date.now() - last >= every) beat();
    };
    const timer = window.setInterval(beat, every);
    document.addEventListener("visibilitychange", shown);
    window.addEventListener("online", beat);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", shown);
      window.removeEventListener("online", beat);
    };
  }, [every]);
}

// Сегодня по часам компании. Вкладку не закрывают на ночь: утром «За день» стоял на вчерашнем
// числе, а новых отгрузок в нём не было (T62, круг 67). День меняется, когда руки свободны.
export function useToday(): string {
  const [day, setDay] = useState(() => today());
  usePulse(() => setDay(today()));
  return day;
}

// Наступил новый день — список читается заново.
export function useDayTurn(refresh: () => void) {
  const day = useToday();
  const seen = useRef(day);
  useEffect(() => {
    if (seen.current === day) return;
    seen.current = day;
    refresh();
  }, [day, refresh]);
}

// Число непрочитанных диалогов для меню (T66). Меню не двигает строки под рукой, поэтому число
// читается и при открытом окне, и в спрятанной вкладке: там его показывает имя вкладки.
// Раздел «Сообщения» открыт — он читает список чаще и сообщает число сам: on = false.
export const UNREAD_MS = 30_000;
export function useUnread(on: boolean, has: boolean): [number, (count: number) => void] {
  const [count, setCount] = useState(0);
  const load = useCallback(
    () => getJson<{ dialogs: number }>("/api/v1/chat/unread").then((data) => data.dialogs),
    [],
  );
  useCounter(on && has, load, UNREAD_MS, setCount);
  return [count, setCount];
}

// Уведомления на устройство (T67): CRM открылась — адрес устройства у сервера свежий; нажали на
// уведомление — открываются «Сообщения»; «Сообщения» на экране — уведомление убрано. Число стоит и
// на значке установленной CRM.
export function useAlertsHere(
  me: Me,
  has: boolean,
  inChat: boolean,
  unread: number,
  toChat: () => void,
) {
  const mine = has && !me.viewed;
  useEffect(() => {
    if (mine) keepAlerts(me.id).catch(() => undefined); // нет связи — в другой раз
  }, [mine, me.id]);
  const go = useRef(toChat);
  useEffect(() => {
    go.current = toChat;
  });
  useEffect(() => {
    const place = mine && !inChat ? navigator.serviceWorker : undefined;
    const said = (event: MessageEvent) => event.data?.open === "chat" && go.current();
    place?.addEventListener("message", said);
    return () => place?.removeEventListener("message", said);
  }, [mine, inChat]);
  useEffect(() => {
    if (!mine || !inChat) return;
    const clear = () => document.hidden || void clearAlerts().catch(() => undefined);
    clear();
    document.addEventListener("visibilitychange", clear);
    window.addEventListener("focus", clear);
    return () => {
      document.removeEventListener("visibilitychange", clear);
      window.removeEventListener("focus", clear);
    };
  }, [mine, inChat]);
  useEffect(() => {
    if (mine) navigator.setAppBadge?.(unread).catch(() => undefined);
  }, [mine, unread]);
}

// Претензии ждут шага сотрудника. Технолог, склад и бухгалтер узнавали о них, только открыв раздел
// (T62, круг 74). Шаг сделан — окно претензии сообщает событием, и число меняется сразу.
export const CLAIMS_MS = 60_000;
const CLAIMS_EVENT = "aae-claims";
export const claimsMoved = () => void window.dispatchEvent(new Event(CLAIMS_EVENT));
// Списки с претензиями под окном: шаг сделали или вернули — они читают себя заново.
export const useClaimsMoved = (reload: () => void) => useMoved(CLAIMS_EVENT, reload);
// Ответ 1С по акту сверки человек увидел в карточке: строка уходит с экрана дня (T62).
const ACTS_EVENT = "aae-acts";
export const actsMoved = () => void window.dispatchEvent(new Event(ACTS_EVENT));
export const useActsMoved = (reload: () => void) => useMoved(ACTS_EVENT, reload);

function useMoved(event: string, reload: () => void) {
  const run = useRef(reload);
  useEffect(() => {
    run.current = reload;
  });
  useEffect(() => {
    const moved = () => run.current();
    window.addEventListener(event, moved);
    return () => window.removeEventListener(event, moved);
  }, [event]);
}
export function useClaimsWait(has: boolean): number {
  const [count, setCount] = useState(0);
  const load = useCallback(
    () => getJson<{ count: number }>("/api/v1/claims/waiting").then((data) => data.count),
    [],
  );
  useCounter(has, load, CLAIMS_MS, setCount, CLAIMS_EVENT);
  return count;
}

// Срок документа выходил молча: агент переставал его предлагать, а клиент просил сертификат, которого
// уже нет (T62, круг 79). Файл заменили — число меняется сразу.
export const FILES_MS = 5 * 60_000;
const FILES_EVENT = "aae-files";
export const filesMoved = () => void window.dispatchEvent(new Event(FILES_EVENT));
// asked — документы, которых ждут клиенты: просьба из заказа (D-310).
// bare — сертификаты и фото, у которых не указан товар (T62, круг 114).
export type FilesDue = { count: number; asked: number; bare: number };
const NO_FILES: FilesDue = { count: 0, asked: 0, bare: 0 };
export function useFilesDue(has: boolean): FilesDue {
  const [due, setDue] = useState(NO_FILES);
  const load = useCallback(
    () =>
      getJson<Partial<FilesDue>>("/api/v1/library/due").then((data) => ({ ...NO_FILES, ...data })),
    [],
  );
  useCounter(has, load, FILES_MS, setDue, FILES_EVENT);
  return due;
}

// Обмен с 1С стоит, а остаток, цена и долг на экране выглядят свежими (T62, круг 81).
export const ONEC_MS = 5 * 60_000;
export function useOnecSince(has: boolean): string | null {
  const [since, setSince] = useState<string | null>(null);
  const load = useCallback(
    () => getJson<{ since: string | null }>("/api/v1/exchange/late").then((data) => data.since),
    [],
  );
  useCounter(has, load, ONEC_MS, setSince);
  return since;
}

// Число в меню: читается сразу, по часам, при возврате во вкладку и в сеть, по событию.
function useCounter<T>(
  on: boolean,
  read: () => Promise<T>,
  every: number,
  tell: (count: T) => void,
  event = "online",
) {
  useEffect(() => {
    if (!on) return;
    let active = true;
    const load = () => {
      if (!navigator.onLine) return;
      read()
        .then((count) => active && tell(count))
        .catch(() => undefined); // нет связи — стоит последнее число, раздел скажет об ошибке сам
    };
    const shown = () => document.hidden || load();
    load();
    const timer = window.setInterval(load, every);
    document.addEventListener("visibilitychange", shown);
    window.addEventListener("online", load);
    window.addEventListener(event, load);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", shown);
      window.removeEventListener("online", load);
      window.removeEventListener(event, load);
    };
  }, [on, read, every, tell, event]);
}

// Поле поиска и дата отбора не в счёт: запрос тот же, строки обновятся под ним. Курсор остаётся в
// дате отбора часами, и список под ней стоял старым.
function handsBusy(): boolean {
  if (document.querySelector("dialog[open]")) return true;
  const at = document.activeElement;
  if (at?.matches('[type="date"]') && at.closest(".pay-bar, .toolbar")) return false;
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

// Человек увидел блок: в длинной карточке он стоит ниже края экрана, и «прочитано» при её открытии
// было бы неправдой (T62). Срабатывает 1 раз, пока on не сменится.
export function useOnScreen<T extends HTMLElement>(on: boolean, run: () => void) {
  const box = useRef<T>(null);
  const call = useRef(run);
  useEffect(() => {
    call.current = run;
  });
  useEffect(() => {
    if (!on || !box.current) return;
    if (typeof IntersectionObserver === "undefined") return call.current();
    const watch = new IntersectionObserver((rows) => {
      if (!rows.some((row) => row.isIntersecting)) return;
      watch.disconnect();
      call.current();
    });
    watch.observe(box.current);
    return () => watch.disconnect();
  }, [on]);
  return box;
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

// Поле ответа растёт вместе с текстом. Safari до версии 26.2 не знает field-sizing: на таком
// iPhone видна была 1 строка ответа из 5. Там высоту по тексту ставит код, предел — в стилях.
export function useGrowing(fieldRef: { current: HTMLTextAreaElement | null }) {
  useLayoutEffect(() => {
    const box = fieldRef.current;
    if (!box || globalThis.CSS?.supports("field-sizing", "content")) return;
    box.style.height = "auto";
    box.style.height = `${box.scrollHeight}px`;
  });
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
