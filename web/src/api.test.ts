import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  fetchMe,
  fetchSetup,
  getFile,
  getJson,
  login,
  logout,
  postJson,
  SESSION_END,
  setup,
  upload,
  UPLOAD_MAX,
} from "./api";
import { errorText, t } from "./strings";

const me = {
  email: "a@b.kz",
  first_name: "",
  last_name: "",
  role: "manager",
  menu: ["my_day"],
  actions: [],
};

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function clearCookies() {
  for (const part of document.cookie.split(";")) {
    const name = part.split("=")[0].trim();
    if (name) document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
  }
}

function tokenOf(init: RequestInit | undefined): string | null {
  return new Headers(init?.headers).get("X-CSRFToken");
}

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  clearCookies();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("fetchMe", () => {
  it("says that nobody is logged in", async () => {
    fetchMock.mockResolvedValueOnce(json(401, { detail: "Unauthorized" }));
    expect(await fetchMe()).toBe("anonymous");
  });

  it("returns the user", async () => {
    fetchMock.mockResolvedValueOnce(json(200, me));
    expect(await fetchMe()).toEqual(me);
  });

  it("throws on a server error", async () => {
    fetchMock.mockResolvedValueOnce(json(500, {}));
    await expect(fetchMe()).rejects.toBeInstanceOf(ApiError);
  });
});

describe("closed session", () => {
  const ended = vi.fn<(kind: string) => void>();
  const onEnd = (event: Event) => ended((event as CustomEvent<string>).detail);
  beforeEach(() => {
    ended.mockReset();
    window.addEventListener(SESSION_END, onEnd);
  });
  afterEach(() => window.removeEventListener(SESSION_END, onEnd));

  it.each([
    [423, "locked", "locked"],
    [401, "unauthorized", "anonymous"],
  ])("answer %i %s shows the %s screen", async (status, code, kind) => {
    fetchMock.mockResolvedValueOnce(json(status, { error: code }));
    await expect(getJson("/api/v1/orders/list")).rejects.toBeInstanceOf(ApiError);
    expect(ended).toHaveBeenCalledExactlyOnceWith(kind);
  });

  it("wrong password at login and a refusal keep the screen", async () => {
    document.cookie = "csrftoken=x; path=/";
    fetchMock.mockResolvedValueOnce(json(401, { error: "invalid_credentials" }));
    await expect(login("a@b.kz", "x")).rejects.toBeInstanceOf(ApiError);
    fetchMock.mockResolvedValueOnce(json(403, { error: "forbidden" }));
    await expect(getJson("/api/v1/orders/list")).rejects.toBeInstanceOf(ApiError);
    expect(ended).not.toHaveBeenCalled();
  });

  it("fetchMe tells a locked session from no session", async () => {
    fetchMock.mockResolvedValueOnce(json(423, { error: "locked" }));
    expect(await fetchMe()).toBe("locked");
  });
});

describe("login", () => {
  it("gets the CSRF cookie first and sends the token", async () => {
    fetchMock.mockImplementationOnce(async () => {
      document.cookie = "csrftoken=tok%2B1; path=/";
      return json(200, { ok: true });
    });
    fetchMock.mockResolvedValueOnce(json(200, me));

    expect(await login("a@b.kz", "secret")).toEqual(me);

    expect(fetchMock.mock.calls[0][0]).toBe("/api/auth/csrf");
    const [url, init] = fetchMock.mock.calls[1];
    expect(url).toBe("/api/auth/login");
    expect(init?.method).toBe("POST");
    expect(tokenOf(init)).toBe("tok+1");
    expect(JSON.parse(init?.body as string)).toEqual({ email: "a@b.kz", password: "secret" });
  });

  it("does not ask for the cookie again when it exists", async () => {
    document.cookie = "csrftoken=abc; path=/";
    fetchMock.mockResolvedValueOnce(json(200, me));
    await login("a@b.kz", "secret");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("gives the error code of the server", async () => {
    document.cookie = "csrftoken=abc; path=/";
    fetchMock.mockResolvedValueOnce(json(401, { error: "invalid_credentials" }));
    await expect(login("a@b.kz", "bad")).rejects.toMatchObject({
      status: 401,
      code: "invalid_credentials",
    });
  });

  it("gives server_error when the answer is not JSON", async () => {
    document.cookie = "csrftoken=abc; path=/";
    fetchMock.mockResolvedValueOnce(new Response("<html>Bad Gateway</html>", { status: 502 }));
    await expect(login("a@b.kz", "x")).rejects.toMatchObject({ status: 502, code: "server_error" });
  });

  it("gives server_error when the network fails", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(login("a@b.kz", "x")).rejects.toMatchObject({ status: 0, code: "server_error" });
  });
});

describe("logout", () => {
  it("sends a POST with the token", async () => {
    document.cookie = "csrftoken=abc; path=/";
    fetchMock.mockResolvedValueOnce(json(200, { ok: true }));
    await logout();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/auth/logout");
    expect(tokenOf(init)).toBe("abc");
  });
});

describe("errorText", () => {
  it("has a text for each code", () => {
    for (const code of Object.keys(t.errors)) {
      expect(errorText(code)).toBe(t.errors[code]);
    }
  });

  it("uses the server_error text for an unknown code", () => {
    expect(errorText("something_new")).toBe(t.errors.server_error);
  });
});

describe("getJson", () => {
  it("puts filled parameters into the address and skips empty ones", async () => {
    fetchMock.mockResolvedValueOnce(json(200, { total: 0 }));
    expect(
      await getJson("/api/v1/clients", { q: "ТОО Ромашка", city: "", offset: 0, flag: undefined }),
    ).toEqual({
      total: 0,
    });
    const [address, init] = fetchMock.mock.calls[0];
    expect(address).toBe(
      "/api/v1/clients?q=%D0%A2%D0%9E%D0%9E+%D0%A0%D0%BE%D0%BC%D0%B0%D1%88%D0%BA%D0%B0&offset=0",
    );
    expect(init?.method).toBe("GET");
    expect(tokenOf(init)).toBeNull();
  });

  it("throws the error code of the server", async () => {
    fetchMock.mockResolvedValueOnce(json(403, { error: "forbidden" }));
    await expect(getJson("/api/v1/clients")).rejects.toMatchObject({
      status: 403,
      code: "forbidden",
    });
  });
});

describe("postJson and upload", () => {
  beforeEach(() => {
    document.cookie = "csrftoken=abc";
  });

  it("posts a body with the CSRF token", async () => {
    fetchMock.mockResolvedValueOnce(json(200, { id: 7 }));
    expect(await postJson("/api/v1/clients/imports/7/commit")).toEqual({ id: 7 });
    const init = fetchMock.mock.calls[0][1];
    expect(tokenOf(init)).toBe("abc");
    expect(init?.body).toBe("{}");
  });

  it("sends a file as form data and lets the browser set the content type", async () => {
    fetchMock.mockResolvedValueOnce(json(200, { id: 1 }));
    const file = new File(["a;b"], "clients.csv", { type: "text/csv" });
    await upload("/api/v1/clients/imports", file);
    const init = fetchMock.mock.calls[0][1];
    expect(tokenOf(init)).toBe("abc");
    expect(new Headers(init?.headers).get("Content-Type")).toBeNull();
    const body = init?.body;
    expect(body).toBeInstanceOf(FormData);
    expect((body as FormData).get("file")).toBeInstanceOf(File);
  });

  it("не отправляет файл, который сервер всё равно не примет", async () => {
    const sized = (size: number) =>
      Object.defineProperty(new File(["x"], "clip.mp4"), "size", { value: size });
    await expect(upload("/api/v1/library", sized(UPLOAD_MAX + 1))).rejects.toMatchObject({
      code: "file_too_big",
    });
    expect(fetchMock).not.toHaveBeenCalled();
    fetchMock.mockResolvedValueOnce(json(200, { id: 1 }));
    await upload("/api/v1/library", sized(UPLOAD_MAX));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    // Число то же, что в тексте отказа и на сервере.
    const server = Object.values(
      import.meta.glob<string>("../../backend/apps/channels/service.py", {
        ...{ query: "?raw", import: "default", eager: true },
      }),
    )[0];
    expect(server).toContain(`\nMAX_UPLOAD = ${UPLOAD_MAX / 1024 / 1024} * 1024 * 1024\n`);
    expect(errorText("file_too_big")).toContain(`${UPLOAD_MAX / 1024 / 1024}\u00a0МБ`);
  });

  it("gives the code of a refused file", async () => {
    fetchMock.mockResolvedValueOnce(json(422, { error: "xls_not_supported" }));
    const file = new File(["x"], "clients.xls");
    await expect(upload("/api/v1/clients/imports", file)).rejects.toBeInstanceOf(ApiError);
    expect(errorText("xls_not_supported")).toBe(t.errors.xls_not_supported);
  });
});

describe("first run", () => {
  it("reads whether the first-run screen is needed", async () => {
    fetchMock.mockResolvedValueOnce(json(200, { needed: true, code: false }));
    expect(await fetchSetup()).toEqual({ needed: true, code: false });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/auth/setup-state");
  });

  it("creates the owner with the CSRF token and gives the server error code", async () => {
    document.cookie = "csrftoken=abc";
    fetchMock.mockResolvedValueOnce(json(200, me));
    expect(await setup("a@b.kz", "Long-Password-1", "")).toEqual(me);
    const init = fetchMock.mock.calls[0][1];
    expect(tokenOf(init)).toBe("abc");
    expect(JSON.parse(String(init?.body))).toEqual({
      email: "a@b.kz",
      password: "Long-Password-1",
      code: "",
    });
    fetchMock.mockResolvedValueOnce(json(422, { error: "weak_password" }));
    await expect(setup("a@b.kz", "short", "")).rejects.toMatchObject({ code: "weak_password" });
    expect(errorText("weak_password")).toBe(t.errors.weak_password);
  });
});

describe("краткий обрыв связи", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  it("чтение повторяет запрос само и отдаёт данные", async () => {
    fetchMock
      .mockResolvedValueOnce(new Response("Bad Gateway", { status: 502 }))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(json(200, { items: [1] }));
    const answer = getJson("/api/v1/clients");
    await vi.runAllTimersAsync();
    expect(await answer).toEqual({ items: [1] });
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("после 2 повторов говорит об ошибке", async () => {
    fetchMock.mockImplementation(() =>
      Promise.resolve(new Response("Bad Gateway", { status: 502 })),
    );
    const answer = expect(getJson("/api/v1/clients")).rejects.toMatchObject({
      status: 502,
      code: "server_error",
    });
    await vi.runAllTimersAsync();
    await answer;
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("сети нет: код тот же, что у сбоя сервера", async () => {
    fetchMock.mockRejectedValue(new TypeError("offline"));
    const answer = expect(getJson("/api/v1/clients")).rejects.toMatchObject({
      status: 0,
      code: "server_error",
    });
    await vi.runAllTimersAsync();
    await answer;
  });

  it("вход в CRM тоже ждёт: профиль читается со второго раза", async () => {
    fetchMock
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(json(200, me));
    const answer = fetchMe();
    await vi.runAllTimersAsync();
    expect(await answer).toEqual(me);
  });

  it("ответ сервера с кодом и сбой в коде не повторяет", async () => {
    fetchMock.mockResolvedValueOnce(json(502, { error: "model_unavailable" }));
    await expect(getJson("/api/v1/agent")).rejects.toMatchObject({ code: "model_unavailable" });
    fetchMock.mockResolvedValueOnce(json(500, {}));
    await expect(getJson("/api/v1/agent")).rejects.toMatchObject({ status: 500 });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("запись не повторяет: сообщение ушло бы 2 раза", async () => {
    document.cookie = "csrftoken=abc; path=/";
    fetchMock.mockImplementation(() =>
      Promise.resolve(new Response("Bad Gateway", { status: 502 })),
    );
    const answer = expect(postJson("/api/v1/chat/send")).rejects.toMatchObject({ status: 502 });
    await vi.runAllTimersAsync();
    await answer;
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

it("файл приходит со своим именем из заголовка, русское имя целиком", async () => {
  const header = `inline; filename*=utf-8''${encodeURIComponent("Накладная 4771.pdf")}`;
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve(new Response("%PDF", { headers: { "Content-Disposition": header } })),
    ),
  );
  const file = await getFile("/api/v1/orders/7/files/3?view=1");
  expect(file.name).toBe("Накладная 4771.pdf");
  expect(await file.blob.text()).toBe("%PDF");
});
