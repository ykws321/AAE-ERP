// Отметки склада без связи (S64, A-017). Обрыв связи при отметке «Собран» или «Товара нет»:
// отметка ложится в очередь браузера (localStorage). Очередь переживает перезагрузку страницы
// и уходит на сервер, когда связь вернулась. Отгрузка в очередь не идёт: она меняет срок оплаты.
import { ApiError } from "./api";
import { now } from "./clock";

export type MarkPath = "/packed" | "/missing";

export interface MarkBody {
  packed?: boolean;
  // Состав заказа, который видел кладовщик: отметка из очереди не ляжет на другой (D-307).
  seen?: string;
  line_id?: number;
  missing?: boolean;
  note?: string;
}

export interface Mark {
  id: string;
  order: number;
  path: MarkPath;
  body: MarkBody;
  // Текст отметки для человека: «Собран», «строка 3: «Товара нет»».
  label: string;
  at: string;
  // Чья отметка (T62): на общем телефоне склада её отправляет только тот, кто её поставил.
  who?: number;
}

// Отметка, которую сервер не принял после возврата связи: заказ изменился, пока связи не было.
export interface Rejected {
  order: number;
  label: string;
  code: string;
  who?: number;
}

export interface Box {
  marks: Mark[];
  rejected: Rejected[];
}

type Store = Pick<Storage, "getItem" | "setItem">;

export const OUTBOX_KEY = "aae.stock.outbox";
// Событие окна: очередь изменилась. Окно заказа и строка состояния читают очередь заново.
export const OUTBOX_EVENT = "aae-outbox";
export const QUEUED: readonly string[] = ["/packed", "/missing"];

function isMark(value: unknown): value is Mark {
  if (!value || typeof value !== "object") return false;
  const item = value as Record<string, unknown>;
  return (
    typeof item.id === "string" &&
    typeof item.order === "number" &&
    typeof item.label === "string" &&
    QUEUED.includes(String(item.path)) &&
    !!item.body &&
    typeof item.body === "object"
  );
}

export function readBox(store: Store): Box {
  try {
    const raw: unknown = JSON.parse(store.getItem(OUTBOX_KEY) ?? "{}");
    const box = (raw && typeof raw === "object" ? raw : {}) as Partial<Box>;
    return {
      marks: Array.isArray(box.marks) ? box.marks.filter(isMark) : [],
      rejected: Array.isArray(box.rejected) ? box.rejected : [],
    };
  } catch {
    return { marks: [], rejected: [] };
  }
}

function writeBox(store: Store, box: Box): Box {
  store.setItem(OUTBOX_KEY, JSON.stringify(box));
  if (typeof window !== "undefined") window.dispatchEvent(new Event(OUTBOX_EVENT));
  return box;
}

// Очередь лежит в браузере, а вошли на нём разные люди: чужую отметку сервер записал бы на того,
// кто вошёл вторым (T62). Отметка без имени — от прежней версии CRM: она своя.
const isOwn = (item: { who?: number }, who: number) => (item.who ?? who) === who;

export function ownBox(box: Box, who: number): Box {
  return {
    marks: box.marks.filter((mark) => isOwn(mark, who)),
    rejected: box.rejected.filter((item) => isOwn(item, who)),
  };
}

export function othersMarks(box: Box, who: number): Mark[] {
  return box.marks.filter((mark) => !isOwn(mark, who));
}

export function dropOthers(store: Store, who: number): Box {
  return writeBox(store, ownBox(readBox(store), who));
}

// Отметка с тем же предметом заменяет прежнюю: на сервер уходит последнее решение кладовщика.
function subject(mark: Pick<Mark, "order" | "path" | "body" | "who">): string {
  const what = mark.path === "/missing" ? `missing/${mark.body.line_id}` : "packed";
  return `${mark.who}/${mark.order}/${what}`;
}

export function queue(
  store: Store,
  mark: Pick<Mark, "order" | "path" | "body" | "label" | "who">,
  at: Date = now(),
): Box {
  const box = readBox(store);
  const key = subject(mark);
  const id = `${at.getTime()}-${Math.random().toString(36).slice(2, 8)}`;
  return writeBox(store, {
    marks: [
      ...box.marks.filter((item) => subject(item) !== key),
      { ...mark, id, at: at.toISOString() },
    ],
    rejected: box.rejected,
  });
}

// Легла ли отметка в очередь. Память браузера полна или закрыта — отметки нет, и человек обязан
// это увидеть: «ждёт связи» было бы неправдой (T62, круг 133).
export function keep(store: Store, mark: Parameters<typeof queue>[1]): boolean {
  try {
    queue(store, mark);
    return true;
  } catch {
    return false;
  }
}

export function pendingFor(box: Box, orderId: number, who: number): Mark[] {
  return ownBox(box, who).marks.filter((mark) => mark.order === orderId);
}

interface Marked {
  actions: string[];
  lines_items: { id: number; missing: boolean; missing_note: string }[];
}

// Заказ с отметками, которые ждут связи (T62): окно показывает последнее решение кладовщика.
// Раньше строка выглядела неотмеченной, и отменить ошибку без связи было нечем.
export function withMarks<T extends Marked>(order: T, marks: Mark[]): T {
  if (marks.length === 0) return order;
  const swap = (from: string, to: string, actions: string[]) =>
    actions.map((action) => (action === from ? to : action));
  const marked = marks.reduce((seen, { path, body }) => {
    if (path === "/packed") {
      const done = body.packed !== false;
      const actions = swap(done ? "pack" : "unpack", done ? "unpack" : "pack", seen.actions);
      return { ...seen, actions };
    }
    const missing = body.missing !== false;
    return {
      ...seen,
      // «Товара нет» снимает сборку: так же решает сервер.
      actions: missing ? swap("unpack", "pack", seen.actions) : seen.actions,
      lines_items: seen.lines_items.map((line) =>
        line.id === body.line_id
          ? { ...line, missing, missing_note: missing ? (body.note ?? "") : "" }
          : line,
      ),
    };
  }, order);
  // Со строкой «товара нет» сервер не примет ни сборку, ни отгрузку: отметка ушла бы в отказ.
  if (!marked.lines_items.some((line) => line.missing)) return marked;
  return {
    ...marked,
    actions: marked.actions.filter((action) => action !== "pack" && action !== "ship"),
  };
}

// Нет связи с CRM: fetch не дошёл до сервера (0) или прокси не достал сервер CRM (502–504).
export function isNoLink(problem: unknown): boolean {
  return problem instanceof ApiError && [0, 502, 503, 504].includes(problem.status);
}

// Отметка ждёт следующей попытки: нет связи, вход истёк (401), сервер занят (429, 5xx).
// Отказ по существу (4xx) не повторяется: отметка уходит в список «не принято».
export function waits(problem: ApiError): boolean {
  return (
    isNoLink(problem) || problem.status === 401 || problem.status === 429 || problem.status >= 500
  );
}

// Повтор уже принятой отметки «Собран»: сервер отвечает already_packed. Цель отметки достигнута.
function alreadyDone(mark: Mark, problem: ApiError): boolean {
  return mark.path === "/packed" && mark.body.packed === true && problem.code === "already_packed";
}

let running: Promise<{ sent: number; left: number }> | null = null;

// Отправка очереди по порядку. Нет связи — отправка стоит, отметки ждут. Отказ по существу —
// отметка уходит в список «не принято», кладовщик видит причину. Очередь читается заново
// перед каждым шагом: другая вкладка могла добавить отметку.
export function flush(
  store: Store,
  who: number,
  send: (mark: Mark) => Promise<unknown>,
): Promise<{ sent: number; left: number }> {
  if (running) return running;
  running = (async () => {
    let sent = 0;
    try {
      for (;;) {
        const next = ownBox(readBox(store), who).marks[0];
        if (!next) break;
        let rejected: Rejected | null = null;
        try {
          await send(next);
        } catch (problem) {
          if (!(problem instanceof ApiError) || waits(problem)) break;
          if (!alreadyDone(next, problem)) {
            rejected = { order: next.order, label: next.label, code: problem.code, who };
          }
        }
        const box = readBox(store);
        writeBox(store, {
          marks: box.marks.filter((mark) => mark.id !== next.id),
          rejected: rejected ? [...box.rejected, rejected] : box.rejected,
        });
        if (!rejected) sent += 1;
      }
    } finally {
      running = null;
    }
    return { sent, left: ownBox(readBox(store), who).marks.length };
  })();
  return running;
}

export function dismissRejected(store: Store, who: number): Box {
  const box = readBox(store);
  return writeBox(store, { ...box, rejected: box.rejected.filter((item) => !isOwn(item, who)) });
}
