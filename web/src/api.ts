// Запросы к серверу. Сессия хранится в cookie. Каждый POST несёт токен CSRF.
import { learnClock } from "./clock";
import { forgetTyped } from "./typed";

export type Me = {
  id: number;
  email: string;
  first_name: string;
  last_name: string;
  role: string;
  menu: string[];
  actions: string[];
  // Второй фактор (T12): включён; роль обязана войти с кодом, а код не настроен.
  second_factor: boolean;
  second_factor_required: boolean;
  second_factor_setup: boolean;
  // Экран сотрудника смотрит руководитель (S96): только чтение.
  viewed: boolean;
  // Обучение (T103): глава → «done», «skipped» или шаг. Прежний сервер поля не шлёт.
  guide?: Record<string, string>;
};

// Ответ на пароль: вход готов или нужен код приложения.
export type LoginStep = Me | { second_factor: true; email?: undefined };

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string) {
    super(code);
    this.status = status;
    this.code = code;
  }
}

function csrfToken(): string {
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

// Телефон вышел из сети офиса (T62): адрес CRM не отказывает, а молчит, и браузер ждал бы его
// минутами: на экране вечная «Загрузка…», кнопка выключена. Ответа долго нет — спрашиваем у того же
// адреса лёгкий файл. Молчит и он — связи нет. Отвечает — CRM занята, ждём её дальше: черновик
// агента и прайс в PDF готовятся долго.
const HUSH_MS = 6000;
const PROBE_MS = 4000;
// Файл занимает весь канал: лёгкий запрос идёт рядом с ним медленно.
const PROBE_FILE_MS = 30_000;

async function linkAlive(limit: number): Promise<boolean> {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), limit);
  try {
    await fetch("/manifest.webmanifest", { cache: "no-store", signal: stop.signal });
    return true;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

// Запись в данные CRM. Вход и замок ничего не создают, предпросмотр и расчёт только читают.
type Call = RequestInit & { reads?: boolean; file?: boolean };
const READS = /^\/api\/auth\/|\/(preview|simulate|suggest)(\?|$)/;
const isWrite = (path: string, init: Call) =>
  init.method === "POST" && !init.reads && !READS.test(path);

// Ответ целиком. Тело приходит отдельно от заголовков, и связь рвётся посреди него: «200» без тела
// закрывал запись как удавшуюся, а половина списка висела вечной «Загрузкой…» (T62, круг 109).
type Answer = { response: Response; data: unknown };

async function bodyOf(response: Response, file = false): Promise<unknown> {
  if (file && response.ok) return response.blob();
  try {
    return await response.json();
  } catch (problem) {
    if ((problem as Error).name === "SyntaxError") return undefined; // не JSON, но пришло целиком
    throw problem;
  }
}

async function ask(path: string, init: Call = {}): Promise<Answer> {
  const stop = new AbortController();
  let limit = init.body instanceof FormData ? PROBE_FILE_MS : PROBE_MS;
  let over = false;
  let timer: ReturnType<typeof setTimeout>;
  const watch = () => {
    timer = setTimeout(async () => {
      const given = limit;
      const alive = await linkAlive(given);
      if (over) return;
      if (alive || given !== limit) watch();
      else stop.abort();
    }, HUSH_MS);
  };
  watch();
  const sent = Date.now();
  try {
    const response = await fetch(path, {
      credentials: "same-origin",
      ...init,
      signal: stop.signal,
    });
    learnClock(response.headers?.get("Date"), sent);
    limit = PROBE_FILE_MS; // большой список занимает канал так же, как файл
    const data = await bodyOf(response, init.file);
    // «Успех» без данных CRM: ответила страница роутера или прокси.
    if (response.ok && data === undefined && response.status !== 204) throw new Error("not ours");
    return { response, data };
  } catch {
    // Запись могла дойти, пока ответ терялся: связь замолчала или оборвалась — всё равно.
    if (isWrite(path, init)) throw new ApiError(0, "no_answer_write");
    throw new ApiError(0, stop.signal.aborted ? "no_answer" : "server_error");
  } finally {
    over = true;
    clearTimeout(timer!);
  }
}

async function ensureCsrf(): Promise<void> {
  if (!csrfToken()) await ask("/api/auth/csrf");
}

function errorCode(body: unknown): string {
  if (body && typeof body === "object" && "error" in body && typeof body.error === "string") {
    return body.error;
  }
  return "server_error";
}

// Ответ на запись потерялся (T62, круг 109): заказ мог уже стоять в базе, а человек нажимает ещё
// раз. Та же запись уходит с прежним ключом, и сервер не делает её второй раз (D-334).
// Ключ несут только адреса, где повтор создаёт ещё 1 запись. Шаг записи («Собран», «Оплачен»)
// повторять можно: сервер видит, что он сделан. С ключом он бы не прошёл заново после отмены.
// Каждый новый адрес сервера относят к 1 из 2 групп: backend/tests/test_once.py.
// prettier-ignore
const CREATES = [
  "/acts", "/campaigns", "/cards", "/chains", "/claims", "/clients", "/copy", "/criteria",
  "/deals", "/demand/lost", "/dialogs", "/files", "/forward", "/grids", "/imports", "/industries",
  "/launches", "/library", "/lists", "/order", "/orders", "/photos", "/profile/facts", "/samples",
  "/send", "/send-contact", "/send-file", "/send-library", "/send-voice", "/skills", "/tasks",
  "/to-note", "/users", "/versions", "/waiting",
];
const UNSURE_MS = 10 * 60_000;
type Unsure = { path: string; body: string; key: string; at: number };
let unsure: Unsure[] = [];

function bodyMark(body: RequestInit["body"]): string {
  if (!(body instanceof FormData)) return String(body);
  const parts = [...body].map(([name, value]) =>
    value instanceof File ? `${name}=${value.name}:${value.size}` : `${name}=${value}`,
  );
  return parts.join("\n");
}

async function create(path: string, init: Call): Promise<Answer> {
  const body = bodyMark(init.body);
  const same = (row: Unsure) => row.path === path && row.body === body;
  unsure = unsure.filter((row) => Date.now() - row.at < UNSURE_MS);
  const key = unsure.find(same)?.key ?? crypto.randomUUID();
  const settle = (known: boolean, done = false) => {
    // Другая запись по этому адресу прошла: человек пошёл дальше, старая больше не повтор.
    // Файлы уходят по нескольку сразу: один другому не ответ.
    const further = done && !(init.body instanceof FormData);
    unsure = unsure.filter((row) => !same(row) && !(further && row.path === path));
    if (!known) unsure.push({ path, body, key, at: Date.now() });
  };
  try {
    const answer = await ask(path, { ...init, headers: { ...init.headers, "X-Once": key } });
    const { status, ok } = answer.response;
    const running = status === 409 && errorCode(answer.data) === "still_running";
    settle(!running && !GATEWAY.includes(status), ok);
    return answer;
  } catch (problem) {
    settle(false);
    throw problem;
  }
}

async function send(path: string, init: Call): Promise<Answer> {
  if (init.method === "POST") {
    await ensureCsrf();
    init.headers = { ...init.headers, "X-CSRFToken": csrfToken() };
  }
  const writes = isWrite(path, init);
  const creates = writes && CREATES.some((end) => path.endsWith(end));
  const answer = await (creates ? create(path, init) : ask(path, init));
  const { response } = answer;
  if (!response.ok) {
    let code = errorCode(answer.data);
    if (writes && code === "server_error" && GATEWAY.includes(response.status)) {
      // CRM перезапускалась: запись могла пройти до этого. Сеть цела: ответил прокси (круг 150).
      code = "gateway_write";
    }
    // Сервер закрыл экран (S95): блокировка после простоя или вход закрыт с другого устройства.
    if (!path.startsWith("/api/auth/") && (response.status === 423 || code === "unauthorized")) {
      window.dispatchEvent(new CustomEvent<SessionEnd>(SESSION_END, { detail: sessionEnd(code) }));
    }
    // Прав на это нет. Их могли сменить, пока экран открыт: activity.ts сверяет меню.
    if (response.status === 403) window.dispatchEvent(new Event(REFUSED));
    // Просмотр кончился на сервере (S96): экран под полосой уже чужой, грузим свой.
    if (code === "view_over") viewChanged();
    throw new ApiError(response.status, code);
  }
  return answer;
}

// Сервер отказал в праве: экран сверяет, что человеку открыто сейчас (T62, круг 106).
export const REFUSED = "aae-refused";

// Событие для App: показать экран блокировки или вход.
export const SESSION_END = "aae-session-end";
export type SessionEnd = "locked" | "anonymous";
const sessionEnd = (code: string): SessionEnd => (code === "locked" ? "locked" : "anonymous");

// «Смотреть как» (S96) началось или кончилось: весь экран грузится заново под другим человеком.
// Другие вкладки этого браузера узнают об этом через хранилище: сессия у них общая.
const VIEW_KEY = "aae-view-changed";
// Вход, выход и разблокировка (T62): сессия у браузера 1, другие вкладки сверяют, чей у них экран.
const SESSION_KEY = "aae-session-changed";

function tellTabs(key: string): void {
  try {
    window.localStorage.setItem(key, String(Date.now()));
  } catch {
    // Хранилище закрыто: вкладку сверит проверка раз в минуту (activity.ts).
  }
}

export function viewChanged(): void {
  tellTabs(VIEW_KEY);
  reopen();
}

export function watchSession(changed: () => void): () => void {
  const heard = (event: StorageEvent) => {
    if (event.key === SESSION_KEY) changed();
  };
  window.addEventListener("storage", heard);
  return () => window.removeEventListener("storage", heard);
}

// Экран принадлежит другому человеку: набранное не держит его.
export function reopen(): void {
  forgetTyped();
  window.location.assign("/");
}

export function watchView(): () => void {
  const changed = (event: StorageEvent) => {
    if (event.key === VIEW_KEY) reopen();
  };
  window.addEventListener("storage", changed);
  return () => window.removeEventListener("storage", changed);
}

export async function endView(): Promise<void> {
  await post("/api/auth/view/end");
}

function post(
  path: string,
  body: object = {},
  seen?: string | null,
  kind: Pick<Call, "reads" | "file"> = {},
): Promise<Answer> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (seen !== undefined) headers["X-Seen"] = seen ?? "none";
  return send(path, { method: "POST", headers, body: JSON.stringify(body), ...kind });
}

// Связь моргнула или CRM перезапускается (T62): чтение повторяется само, 2 раза.
// Запись не повторяется никогда: первая могла дойти, и сообщение ушло бы 2 раза.
const RETRY_MS = [400, 1500];
const GATEWAY = [0, 502, 503, 504];

async function patient<T>(read: () => Promise<T>): Promise<T> {
  for (const wait of RETRY_MS) {
    try {
      return await read();
    } catch (problem) {
      const blink =
        problem instanceof ApiError &&
        problem.code === "server_error" &&
        GATEWAY.includes(problem.status);
      if (!blink) throw problem;
      await new Promise((done) => setTimeout(done, wait));
    }
  }
  return read();
}

type Params = Record<string, string | number | boolean | undefined>;

// Чтение данных. Пустой параметр в адрес не идёт.
export async function getJson<T>(path: string, params: Params = {}): Promise<T> {
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") query.set(name, String(value));
  }
  const text = query.toString();
  const address = text ? `${path}?${text}` : path;
  return (await patient(() => send(address, { method: "GET" }))).data as T;
}

// seen — время правки записи, которую человек видит: updated_at. Запись целиком (строки заказа, цели
// плана, правила сетки) уходит с ним, и чужую правку сервер стереть не даст (D-236). null — записи
// ещё не было.
export async function postJson<T>(
  path: string,
  body: object = {},
  seen?: string | null,
): Promise<T> {
  return (await post(path, body, seen)).data as T;
}

// Пока человек правил, запись изменил кто-то другой: сервер отказал и ничего не стёр.
export function isChanged(problem: unknown): boolean {
  return problem instanceof ApiError && problem.code === "changed_elsewhere";
}

// Больше этого сервер не примет ни в одном разделе. Отказ приходил после всей отправки: на
// медленной связи человек ждал минуты и узнавал предел в конце (T62, круг 67).
export const UPLOAD_MAX = 16 * 1024 * 1024;

// Отправка файла. Браузер сам ставит заголовок Content-Type с границей частей.
export async function upload<T>(
  path: string,
  file: File,
  fields: Record<string, string> = {},
): Promise<T> {
  if (file.size > UPLOAD_MAX) throw new ApiError(413, "file_too_big");
  // Файл поправили в Excel после выбора: браузер его больше не отдаёт, и отказ выглядел как
  // обрыв связи — «проверьте сеть», сколько ни нажимай (T62, круг 112).
  try {
    await file.slice(0, 1).arrayBuffer();
  } catch {
    throw new ApiError(422, "file_changed");
  }
  const form = new FormData();
  form.append("file", file);
  for (const [name, value] of Object.entries(fields)) form.append(name, value);
  return (await send(path, { method: "POST", body: form })).data as T;
}

// Файл с сервера по POST: прайс в PDF или Excel. Имя файла берётся из заголовка ответа.
export async function postFile(path: string, body: object): Promise<ServerFile> {
  return fileIn(await post(path, body, undefined, { reads: true, file: true }));
}

// Готовый файл: накладная, фото, акт. Окно файла в приложении на iPhone (D-324).
export async function getFile(path: string): Promise<ServerFile> {
  return fileIn(await patient(() => send(path, { method: "GET", file: true })));
}

type ServerFile = { blob: Blob; name: string };

const fileIn = ({ response, data }: Answer): ServerFile => ({
  blob: data as Blob,
  name: fileName(response.headers.get("Content-Disposition") ?? ""),
});

// Имя из Content-Disposition: сначала filename* (UTF-8), затем filename.
export function fileName(header: string): string {
  const encoded = header.match(/filename\*=utf-8''([^;]+)/i);
  if (encoded) {
    try {
      return decodeURIComponent(encoded[1].trim());
    } catch {
      // Испорченное имя: ниже простое имя или запасное.
    }
  }
  const plain = header.match(/filename="([^"]+)"/i);
  return plain ? plain[1] : "file";
}

export async function fetchMe(): Promise<Me | SessionEnd> {
  return patient(async () => {
    const { response, data } = await ask("/api/v1/me");
    if (response.status === 401) return "anonymous";
    if (response.status === 423) return "locked";
    if (!response.ok) {
      throw new ApiError(response.status, "server_error");
    }
    return data as Me;
  });
}

export async function login(email: string, password: string): Promise<LoginStep> {
  const step = (await post("/api/auth/login", { email, password })).data as LoginStep;
  if (step.email) tellTabs(SESSION_KEY); // со вторым фактором вход ещё впереди
  return step;
}

export async function loginCode(code: string): Promise<Me> {
  const { data } = await post("/api/auth/login/code", { code });
  tellTabs(SESSION_KEY);
  return data as Me;
}

// Экран блокировки (S95): чем открыть и чей это вход.
export type LockState = { name: string; email: string; factor: "code" | "password" };

export async function fetchLock(): Promise<LockState> {
  return getJson<LockState>("/api/auth/lock");
}

export async function unlock(secret: string): Promise<Me> {
  const me = await postJson<Me>("/api/auth/unlock", { secret });
  tellTabs(SESSION_KEY);
  return me;
}

// Человек работает: срок сессии и блокировки начинается заново.
export async function touchSession(): Promise<void> {
  await post("/api/auth/alive");
}

export async function logout(): Promise<void> {
  await post("/api/auth/logout");
  tellTabs(SESSION_KEY);
}

export type SetupState = { needed: boolean; code: boolean };

// Нужен ли экран первого запуска: в системе ещё нет пользователей.
export async function fetchSetup(): Promise<SetupState> {
  return (await send("/api/auth/setup-state", { method: "GET" })).data as SetupState;
}

export async function setup(email: string, password: string, code: string): Promise<Me> {
  return postJson<Me>("/api/auth/setup", { email, password, code });
}
