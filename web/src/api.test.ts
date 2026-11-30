import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, fetchMe, login, logout } from "./api";
import { errorText, t } from "./strings";

const me = { email: "a@b.kz", first_name: "", last_name: "", role: "manager", menu: ["my_day"] };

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
  it("returns null when nobody is logged in", async () => {
    fetchMock.mockResolvedValueOnce(json(401, { detail: "Unauthorized" }));
    expect(await fetchMe()).toBeNull();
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
