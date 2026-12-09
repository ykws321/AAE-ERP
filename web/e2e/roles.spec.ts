// Сквозная проба в настоящем браузере (T04): каждая роль входит, видит своё меню,
// открывает каждый раздел и каждый вид раздела, выходит. Ошибка браузера или ответ
// сервера 403 и 5xx в разрешённом разделе — провал. Пользователей создаёт ops/e2e_users.py.
import { expect, test } from "@playwright/test";
import type { Page, Request } from "@playwright/test";
import { railEntries } from "../src/shell";
import { sectionName, t } from "../src/strings";
import { freshCode, knownSecret, remember, stepNow, codeAt } from "./totp";

const PASSWORD = process.env.E2E_PASSWORD ?? "Probe-E2e-2026";
// Порядок важен: владелец платформы первым настраивает код, дальше его вход идёт с шагом кода.
const ROLES = [
  "platform_owner",
  "director",
  "sales_head",
  "team_lead",
  "manager",
  "marketer",
  "technologist",
  "accountant",
  "storekeeper",
  "catalog_keeper",
  "purchaser",
  "cashier",
];

type Me = { email: string; role: string; menu: string[]; second_factor_setup: boolean };

function email(role: string) {
  return `e2e-${role.replace("_", "-")}@example.kz`;
}

function phone(page: Page) {
  return (page.viewportSize()?.width ?? 1440) < 861;
}

// Запросы к API, на которые страница ещё ждёт ответ. «networkidle» Playwright относится к
// загрузке страницы, а не к запросам приложения: тишину API проба считает сама.
const inflight = new WeakMap<Page, Set<Request>>();

async function settle(page: Page) {
  const open = inflight.get(page) ?? new Set();
  // Тишина 2 раза подряд через 100 мс: ответ 1 запроса может запустить следующий.
  for (let quiet = 0; quiet < 2;) {
    await page.waitForTimeout(100);
    quiet = open.size === 0 ? quiet + 1 : 0;
  }
}

// Ошибки страницы и сервера за время пробы. 401 на /me до входа — обычный ответ экрана входа.
function watch(page: Page) {
  const problems: string[] = [];
  const open = new Set<Request>();
  inflight.set(page, open);
  const api = (request: Request) => new URL(request.url()).pathname.startsWith("/api/");
  page.on("request", (request) => api(request) && open.add(request));
  page.on("requestfinished", (request) => open.delete(request));
  page.on("requestfailed", (request) => open.delete(request));
  page.on("pageerror", (error) => problems.push(`pageerror: ${error.message}`));
  page.on("console", (message) => {
    if (message.type() === "error" && !message.text().startsWith("Failed to load resource")) {
      problems.push(`console: ${message.text()}`);
    }
  });
  page.on("response", (response) => {
    const path = new URL(response.url()).pathname;
    if (!path.startsWith("/api/")) return;
    const status = response.status();
    if (status === 401 && path === "/api/v1/me") return;
    if (status === 403 || status >= 500) {
      problems.push(`${status} ${response.request().method()} ${path}`);
    }
  });
  return problems;
}

async function login(page: Page, role: string) {
  await page.goto("/");
  await page.locator("input[type=email]").fill(email(role));
  await page.locator("input[type=password]").fill(PASSWORD);
  await page.locator("button[type=submit]").click();
  await expect(page.locator(".shell, .code-input, .code-gate").first()).toBeVisible();
  if (await page.locator(".code-gate").isVisible()) {
    // Первая настройка кода: ключ под QR-кодом, код из приложения.
    await page.getByRole("button", { name: t.secondFactor.showQr }).click();
    await expect(page.locator(".code-qr")).toBeVisible();
    const secret = (await page.locator(".code-secret").innerText()).replace(/\s/g, "");
    const step = stepNow();
    remember(email(role), secret, step);
    await page.locator(".code-input").fill(codeAt(secret, step));
    await page.getByRole("button", { name: t.secondFactor.confirm }).click();
  } else if (await page.locator(".code-input").isVisible()) {
    expect(knownSecret(email(role)), "ключ кода из первой настройки").toBeTruthy();
    await page.locator(".code-input").fill(await freshCode(email(role)));
    await page.locator("button[type=submit]").click();
  }
  await expect(page.locator(".shell")).toBeVisible();
}

async function menuTitles(page: Page): Promise<string[]> {
  const titles = (selector: string) =>
    page.locator(selector).evaluateAll((items) => items.map((item) => item.getAttribute("title")));
  if (!phone(page)) {
    // Колонка разделов: разделы и группы (D-166). Группа — меню с полными именами разделов.
    const all: string[] = [];
    const items = page.locator(".rail .nav > button[title]");
    for (let index = 0; index < (await items.count()); index += 1) {
      const item = items.nth(index);
      if (!(await item.getAttribute("data-group"))) {
        all.push((await item.getAttribute("title")) ?? "");
        continue;
      }
      await item.click();
      // Меню открывается с переходом: innerText пуст, пока меню не видно. Ждём видимость,
      // текст берём из textContent: он не зависит от отрисовки (урок 136).
      await expect(page.locator(".flyout button").last()).toBeVisible();
      const rest = await page.locator(".flyout button").allTextContents();
      await page.keyboard.press("Escape");
      await expect(page.locator(".flyout")).toHaveCount(0);
      all.push(...rest.map((text) => text.trim()));
    }
    return all;
  }
  const tabs = (await titles(".tabbar button[title]")) as string[];
  const more = page.locator(".tabbar button[aria-haspopup]");
  if (!(await more.count())) return tabs;
  await more.click();
  const rest = (await titles(".more-grid button[title]")) as string[];
  await page.keyboard.press("Escape");
  await expect(page.locator(".more-grid")).toHaveCount(0);
  return [...tabs, ...rest];
}

// Раздел в группе колонки: группа открывает меню, в меню — раздел (D-166).
async function openFromGroup(page: Page, label: string) {
  const groups = page.locator(".rail .nav > button[data-group]");
  for (let index = 0; index < (await groups.count()); index += 1) {
    await groups.nth(index).click();
    await expect(page.locator(".flyout button").last()).toBeVisible();
    const item = page.locator(".flyout button", { hasText: label });
    if (await item.count()) {
      await item.click();
      return;
    }
    await page.keyboard.press("Escape");
    await expect(page.locator(".flyout")).toHaveCount(0);
  }
  throw new Error(`раздел «${label}» не найден в колонке`);
}

async function openSection(page: Page, label: string) {
  if (!phone(page)) {
    const button = page.locator(`.rail .nav > button[title="${label}"]:not([data-group])`);
    if (await button.count()) {
      await button.click();
    } else {
      await openFromGroup(page, label);
    }
  } else {
    const tab = page.locator(`.tabbar button[title="${label}"]`);
    if (await tab.count()) {
      await tab.click();
    } else {
      await page.locator(".tabbar button[aria-haspopup]").click();
      await page.locator(`.more-grid button[title="${label}"]`).click();
    }
  }
  // Раздел открыт, когда страница стоит 1 раз и у неё 1 заголовок:
  // имя раздела или имя выбранного вида (S62). Потом проба ждёт ответы API раздела.
  await expect(page.locator("main.page")).toHaveCount(1);
  await expect(page.locator("main.page h1")).toHaveCount(1);
  await expect(page.locator("main.page h1")).not.toHaveText("");
  // Имя раздела стоит над видами раздела, а у раздела без видов — в заголовке.
  // Виды приходят после первого кадра: проба ждёт, пока одно из 2 мест назовёт раздел.
  await expect
    .poll(async () => {
      const over = await page.locator(".views-title").allTextContents();
      const heading = await page.locator("main.page h1").allTextContents();
      return over.includes(label) || heading.includes(label);
    })
    .toBe(true);
  await settle(page);
  // Каждый раздел меню — готовый экран, а не заглушка «Раздел в разработке».
  await expect(page.getByText(t.sectionInWork)).toHaveCount(0);
  await expect(page.locator("main.page [role=alert]")).toHaveCount(0);
}

// Виды раздела (сохранённые фильтры): каждый открывается без ошибки.
async function openViews(page: Page) {
  const views = page.locator(phone(page) ? ".view-chips button" : ".view-list button");
  const count = await views.count();
  for (let index = 0; index < count; index += 1) {
    await views.nth(index).click();
    await settle(page);
  }
}

async function logout(page: Page) {
  // Выход — в меню профиля: знак в верхней строке телефона или внизу колонки разделов.
  const avatar = page.locator(phone(page) ? ".topbar .avatar" : ".rail .avatar");
  await avatar.click();
  await page.locator(".flyout button", { hasText: t.logout }).click();
  await expect(page.locator("input[type=email]")).toBeVisible();
  expect((await page.request.get("/api/v1/me")).status()).toBe(401);
}

for (const role of ROLES) {
  test(`${role}: вход, меню, все разделы и виды, выход`, async ({ page }) => {
    const problems = watch(page);
    await login(page, role);
    const me = (await (await page.request.get("/api/v1/me")).json()) as Me;
    expect(me.second_factor_setup).toBe(false);
    expect(me.menu.length).toBeGreaterThan(0);
    const order = phone(page)
      ? me.menu
      : railEntries(me.menu).flatMap((entry) =>
          entry.kind === "section" ? [entry.code] : entry.codes,
        );
    const labels = order.map((code) => sectionName(code, me.role));
    expect(labels.every(Boolean), `подписи разделов ${me.menu.join(", ")}`).toBe(true);
    // Телефон: «Все разделы» раскладывает разделы по группам колонки (D-166), порядок другой.
    const seen = await menuTitles(page);
    if (phone(page)) expect([...seen].sort()).toEqual([...labels].sort());
    else expect(seen).toEqual(labels);
    for (const label of labels) {
      await openSection(page, label);
      await openViews(page);
    }
    await logout(page);
    expect(problems).toEqual([]);
  });
}

// Тема экрана (D-176): public/theme.js работает под политикой содержимого Caddy, выбор в профиле
// сильнее темы системы и переживает перезагрузку. тема «Системная» снова следует за системой.
test("тема: выбор в профиле, перезагрузка, возврат к системе", async ({ page }) => {
  const problems = watch(page);
  const bg = () =>
    page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--bg").trim());
  await page.emulateMedia({ colorScheme: "light" });
  await login(page, "manager");
  const html = page.locator("html");
  await expect(html).toHaveAttribute("data-theme", "light");
  await page.locator(phone(page) ? ".topbar .avatar" : ".rail .avatar").click();
  await page.locator(".flyout button", { hasText: t.shell.myProfile }).click();
  const choice = (name: string) => page.getByRole("button", { name, exact: true });
  await choice(t.profile.themes.dark).click();
  await expect(html).toHaveAttribute("data-theme", "dark");
  expect(await bg()).toBe("#161718");
  await page.reload();
  await expect(page.locator(".shell")).toBeVisible();
  await expect(html).toHaveAttribute("data-theme", "dark");
  await page.locator(phone(page) ? ".topbar .avatar" : ".rail .avatar").click();
  await page.locator(".flyout button", { hasText: t.shell.myProfile }).click();
  await expect(choice(t.profile.themes.dark)).toHaveAttribute("aria-pressed", "true");
  await choice(t.profile.themes.system).click();
  await expect(html).toHaveAttribute("data-theme", "light");
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(html).toHaveAttribute("data-theme", "dark");
  expect(await bg()).toBe("#161718");
  expect(problems).toEqual([]);
});
