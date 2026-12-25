// Запросы к серверу. Сессия хранится в cookie. Каждый POST несёт токен CSRF.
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

async function ask(path: string, init: RequestInit = {}): Promise<Response> {
  const stop = new AbortController();
  const limit = init.body instanceof FormData ? PROBE_FILE_MS : PROBE_MS;
  let over = false;
  let timer: ReturnType<typeof setTimeout>;
  const watch = () => {
    timer = setTimeout(async () => {
      const alive = await linkAlive(limit);
      if (over) return;
      if (alive) watch();
      else stop.abort();
    }, HUSH_MS);
  };
  watch();
  try {
    return await fetch(path, { credentials: "same-origin", ...init, signal: stop.signal });
  } catch {
    if (!stop.signal.aborted) throw new ApiError(0, "server_error");
    // Запись могла дойти, пока ответ терялся: повторять её вслепую нельзя.
    throw new ApiError(0, init.method === "POST" ? "no_answer_write" : "no_answer");
  } finally {
    over = true;
    clearTimeout(timer!);
  }
}

async function ensureCsrf(): Promise<void> {
  if (!csrfToken()) await ask("/api/auth/csrf");
}

async function errorCode(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === "object" && "error" in body && typeof body.error === "string") {
      return body.error;
    }
  } catch {
    // Ответ не содержит JSON. Код ошибки ниже.
  }
  return "server_error";
}

async function send(path: string, init: RequestInit): Promise<Response> {
  if (init.method === "POST") {
    await ensureCsrf();
    init.headers = { ...init.headers, "X-CSRFToken": csrfToken() };
  }
  const response = await ask(path, init);
  if (!response.ok) {
    const code = await errorCode(response);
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
  return response;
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

function post(path: string, body: object = {}, seen?: string | null): Promise<Response> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (seen !== undefined) headers["X-Seen"] = seen ?? "none";
  return send(path, { method: "POST", headers, body: JSON.stringify(body) });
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
  const response = await patient(() => send(address, { method: "GET" }));
  return (await response.json()) as T;
}

// seen — время правки записи, которую человек видит: updated_at. Запись целиком (строки заказа, цели
// плана, правила сетки) уходит с ним, и чужую правку сервер стереть не даст (D-236). null — записи
// ещё не было.
export async function postJson<T>(
  path: string,
  body: object = {},
  seen?: string | null,
): Promise<T> {
  return (await (await post(path, body, seen)).json()) as T;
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
  const form = new FormData();
  form.append("file", file);
  for (const [name, value] of Object.entries(fields)) form.append(name, value);
  return (await (await send(path, { method: "POST", body: form })).json()) as T;
}

// Файл с сервера по POST: прайс в PDF или Excel. Имя файла берётся из заголовка ответа.
export async function postFile(path: string, body: object): Promise<ServerFile> {
  return fileIn(await post(path, body));
}

// Готовый файл: накладная, фото, акт. Окно файла в приложении на iPhone (D-324).
export async function getFile(path: string): Promise<ServerFile> {
  return fileIn(await patient(() => send(path, { method: "GET" })));
}

type ServerFile = { blob: Blob; name: string };

const fileIn = async (response: Response): Promise<ServerFile> => ({
  blob: await response.blob(),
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
    const response = await ask("/api/v1/me");
    if (response.status === 401) return "anonymous";
    if (response.status === 423) return "locked";
    if (!response.ok) {
      throw new ApiError(response.status, "server_error");
    }
    return (await response.json()) as Me;
  });
}

export async function login(email: string, password: string): Promise<LoginStep> {
  const response = await post("/api/auth/login", { email, password });
  const step = (await response.json()) as LoginStep;
  if (step.email) tellTabs(SESSION_KEY); // со вторым фактором вход ещё впереди
  return step;
}

export async function loginCode(code: string): Promise<Me> {
  const response = await post("/api/auth/login/code", { code });
  tellTabs(SESSION_KEY);
  return (await response.json()) as Me;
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
  const response = await send("/api/auth/setup-state", { method: "GET" });
  return (await response.json()) as SetupState;
}

export async function setup(email: string, password: string, code: string): Promise<Me> {
  return postJson<Me>("/api/auth/setup", { email, password, code });
}
