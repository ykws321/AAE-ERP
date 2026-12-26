// Телефон вышел из сети офиса (T62, круг 58): адрес CRM молчит. Раньше экран держал «Загрузка…» и
// выключенную кнопку, пока браузер не сдавался сам, — минутами.
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError, fetchMe, getFile, getJson, postJson, upload } from "./api";
import { isNoLink } from "./outbox";
import { errorText } from "./strings";

const PROBE = "/manifest.webmanifest";
// Сеть: какие адреса отвечают. Остальные молчат, пока запрос не отменят.
let replies: (path: string) => Response | null;
let asked: string[];

beforeEach(() => {
  vi.useFakeTimers();
  document.cookie = "csrftoken=abc; path=/";
  asked = [];
  replies = () => null;
  vi.stubGlobal("fetch", (path: string, init: RequestInit = {}) => {
    asked.push(path);
    const reply = replies(path);
    if (reply) return Promise.resolve(reply);
    return new Promise((_, fail) =>
      init.signal?.addEventListener("abort", () => fail(new DOMException("", "AbortError"))),
    );
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

// Чем кончился запрос к этой минуте: код отказа, «ждём» или ответ.
function follow(request: Promise<unknown>) {
  const seen: { now: unknown } = { now: "ждём" };
  request.then(
    (value) => (seen.now = value),
    (problem: unknown) => (seen.now = problem),
  );
  return seen;
}
const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);
const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });

test("чтение: через 10 секунд тишины экран говорит о сети офиса и не ждёт ещё 2 попытки", async () => {
  const seen = follow(getJson("/api/v1/clients"));
  await pass(9900);
  expect(seen.now).toBe("ждём");
  await pass(100);
  expect((seen.now as ApiError).code).toBe("no_answer");
  expect(errorText("no_answer")).toContain("сети офиса");
  // Сеть бывает цела: ПК с CRM спит или обновляется (круг 150).
  expect(errorText("no_answer")).toContain("через минуту");
  await pass(60_000);
  expect(asked).toEqual(["/api/v1/clients", PROBE]);
});

test("запись: тот же срок, но слова другие — она могла дойти", async () => {
  const seen = follow(postJson("/api/v1/clients", { name: "Проба" }));
  await pass(10_000);
  expect((seen.now as ApiError).code).toBe("no_answer_write");
  expect(errorText("no_answer_write")).toContain("нажмите ещё раз");
  expect(isNoLink(seen.now)).toBe(true); // отметка кладовщика ляжет в очередь
  expect(asked.filter((path) => path !== PROBE)).toEqual(["/api/v1/clients"]);
});

test("CRM занята, но жива: долгий ответ ждём до конца", async () => {
  let done: (answer: Response) => void = () => {};
  const slow = new Promise<Response>((ready) => (done = ready));
  replies = (path) => (path === PROBE ? ok({}) : (slow as unknown as Response));
  const seen = follow(postJson("/api/v1/agent/draft"));
  await pass(90_000);
  expect(seen.now).toBe("ждём");
  expect(asked.filter((path) => path === PROBE).length).toBeGreaterThan(5);
  done(ok({ text: "черновик" }));
  await pass(0);
  expect(seen.now).toEqual({ text: "черновик" });
  const total = asked.length;
  await pass(60_000);
  expect(asked.length).toBe(total); // ответ пришёл — проверок больше нет
});

test("ответ пришёл, пока шла проверка связи: он не отменяется", async () => {
  let done: (answer: Response) => void = () => {};
  const late = new Promise<Response>((ready) => (done = ready));
  let signal: AbortSignal | null | undefined;
  vi.stubGlobal("fetch", (path: string, init: RequestInit = {}) => {
    if (path === PROBE)
      return new Promise((_, fail) =>
        init.signal?.addEventListener("abort", () => fail(new Error("тихо"))),
      );
    signal = init.signal;
    return late;
  });
  const seen = follow(getJson("/api/v1/clients"));
  await pass(8000);
  done(ok({ items: [] }));
  await pass(0);
  expect(seen.now).toEqual({ items: [] });
  await pass(10_000);
  expect(signal?.aborted).toBe(false);
});

// Заголовки пришли сразу, тело замолчало на середине (T62, круг 109).
function half(status = 200): Response {
  let tell: (problem: Error) => void = () => {};
  const body = new Promise((_, fail) => (tell = fail));
  const answer = { ok: status < 400, status, headers: new Headers() };
  halves.push(() => tell(new DOMException("", "AbortError")));
  return { ...answer, json: () => body, blob: () => body } as unknown as Response;
}
let halves: (() => void)[] = [];
const cutHalves = (init: RequestInit) =>
  init.signal?.addEventListener("abort", () => halves.forEach((stop) => stop()));

test.each([
  ["список", () => getJson("/api/v1/orders"), "no_answer"],
  ["накладная", () => getFile("/api/v1/orders/5/files/1"), "no_answer"],
  ["запись", () => postJson("/api/v1/orders", { client_id: 7 }), "no_answer_write"],
])("связь пропала посреди ответа (%s): экран говорит об этом", async (_, call, code) => {
  halves = [];
  const quiet = globalThis.fetch;
  vi.stubGlobal("fetch", (path: string, init: RequestInit = {}) => {
    if (path !== PROBE) cutHalves(init);
    return quiet(path, init);
  });
  replies = (path) => (path === PROBE ? null : half());
  const seen = follow(call());
  await pass(35_900); // большой список занимает канал: проверка связи ждёт, как у файла
  expect(seen.now).toBe("ждём");
  await pass(100);
  expect((seen.now as ApiError).code).toBe(code);
  await pass(60_000);
  expect(asked.filter((path) => path !== PROBE)).toHaveLength(1);
});

test("проверка началась до заголовков, а тело уже идёт: ответ не отменяется", async () => {
  let head: (answer: Response) => void = () => {};
  let tail: (body: unknown) => void = () => {};
  let fall: (problem: Error) => void = () => {};
  const late = new Promise<Response>((ready) => (head = ready));
  const body = new Promise((ready, fail) => {
    tail = ready;
    fall = fail;
  });
  vi.stubGlobal("fetch", (path: string, init: RequestInit = {}) =>
    path === PROBE
      ? new Promise((_, fail) =>
          init.signal?.addEventListener("abort", () => fail(new Error("тихо"))),
        )
      : (init.signal?.addEventListener("abort", () => fall(new Error("отменён"))), late),
  );
  const seen = follow(getJson("/api/v1/orders"));
  await pass(9000); // проверка идёт с 6-й секунды, её предел — 10-я
  head({ ok: true, status: 200, json: () => body } as unknown as Response);
  await pass(8000);
  tail({ items: [1] });
  await pass(0);
  expect(seen.now).toEqual({ items: [1] });
});

test("файл занимает канал: проверка ждёт 30 секунд, а не 4", async () => {
  const seen = follow(upload("/api/v1/files", new File(["x"], "x.pdf")));
  await pass(35_900);
  expect(seen.now).toBe("ждём");
  await pass(100);
  expect((seen.now as ApiError).code).toBe("no_answer_write");
});

test("открытие CRM: молчание — тоже отказ, а не вечная «Загрузка…»", async () => {
  const seen = follow(fetchMe());
  await pass(10_000);
  expect((seen.now as ApiError).code).toBe("no_answer");
});
