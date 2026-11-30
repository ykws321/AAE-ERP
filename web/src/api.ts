// Запросы к серверу. Сессия хранится в cookie. Каждый POST несёт токен CSRF.

export type Me = {
  email: string;
  first_name: string;
  last_name: string;
  role: string;
  menu: string[];
};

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

async function ensureCsrf(): Promise<void> {
  if (!csrfToken()) {
    await fetch("/api/auth/csrf", { credentials: "same-origin" });
  }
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

async function post(path: string, body: object = {}): Promise<Response> {
  let response: Response;
  try {
    await ensureCsrf();
    response = await fetch(path, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "server_error");
  }
  if (!response.ok) {
    throw new ApiError(response.status, await errorCode(response));
  }
  return response;
}

export async function fetchMe(): Promise<Me | null> {
  const response = await fetch("/api/v1/me", { credentials: "same-origin" });
  if (response.status === 401) {
    return null;
  }
  if (!response.ok) {
    throw new ApiError(response.status, "server_error");
  }
  return (await response.json()) as Me;
}

export async function login(email: string, password: string): Promise<Me> {
  const response = await post("/api/auth/login", { email, password });
  return (await response.json()) as Me;
}

export async function logout(): Promise<void> {
  await post("/api/auth/logout");
}
