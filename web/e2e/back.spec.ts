// «Назад» и обновление страницы в настоящем браузере (D-201): окно закрывается раньше, чем человек
// уходит из раздела, а место переживает обновление. Пользователей создаёт ops/e2e_users.py.
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { sectionName, t } from "../src/strings";
import type { Client, ClientPage } from "../src/types";

const PASSWORD = process.env.E2E_PASSWORD ?? "Probe-E2e-2026";
const clients = sectionName("clients", "manager");
const views = t.clients.views;

function phone(page: Page) {
  return (page.viewportSize()?.width ?? 1440) < 861;
}

// Выбранное представление: капсула на телефоне, строка колонки на компьютере.
function current(page: Page) {
  const row = phone(page) ? ".view-chips" : ".view-list";
  return page.locator(`${row} button[aria-pressed="true"] > span`);
}

async function pickView(page: Page, name: string) {
  const row = phone(page) ? ".view-chips" : ".view-list";
  await page.locator(`${row} button`).filter({ hasText: name }).click();
  await expect(current(page)).toHaveText(name);
}

test("«Назад» закрывает окно, затем возвращает прошлое место; обновление место не теряет", async ({
  page,
}) => {
  await page.goto("/");
  await page.locator("input[type=email]").fill("e2e-manager@example.kz");
  await page.locator("input[type=password]").fill(PASSWORD);
  await page.locator("button[type=submit]").click();
  await expect(page.locator(".shell")).toBeVisible();
  await expect(page).toHaveURL(/#\/my_day/);

  const bar = phone(page) ? ".tabbar" : ".rail .nav";
  await page.locator(`${bar} button[title="${clients}"]`).click();
  await expect(current(page)).toHaveText(views.list);
  await pickView(page, views.board);
  await expect(page).toHaveURL(/#\/clients\/board$/);
  await expect(page).toHaveTitle(t.shell.tabName(clients, views.board));

  // Окно поверх раздела: «Назад» закрывает окно, раздел и представление на месте.
  const windows = page.locator("dialog[open]");
  await page.getByRole("button", { name: t.deals.newLead }).first().click();
  await expect(windows).toHaveCount(1);
  // Меню окна меряет место от экрана: окно после появления не сдвигает его координаты (T62).
  const corner = await windows.evaluate(async (dialog) => {
    await Promise.all(dialog.getAnimations().map((move) => move.finished));
    const probe = document.createElement("i");
    probe.style.cssText = "position:fixed;left:0;top:0;width:1px;height:1px";
    dialog.append(probe);
    const { x, y } = probe.getBoundingClientRect();
    probe.remove();
    return { x, y };
  });
  expect(corner).toEqual({ x: 0, y: 0 });
  await page.goBack();
  await expect(windows).toHaveCount(0);
  await expect(current(page)).toHaveText(views.board);

  // Набранный текст: «Назад» и крестик открывают вопрос CRM поверх окна (D-250). «Назад» и Esc в
  // вопросе — «нет»: окно и текст на месте. «Закрыть» закрывает оба.
  await page.getByRole("button", { name: t.deals.newLead }).first().click();
  const field = windows.locator("input").first();
  await field.fill("Проба");
  const question = page.locator("dialog.ask[open]");
  await page.goBack();
  await expect(question.getByRole("heading")).toHaveText(t.leaveTyped.title);
  await expect(question.getByRole("button", { name: t.back, exact: true })).toBeFocused();
  await page.goBack();
  await expect(question).toHaveCount(0);
  await expect(field).toHaveValue("Проба");
  await windows.getByRole("button", { name: t.close, exact: true }).click();
  await expect(question).toHaveCount(1);
  await page.keyboard.press("Escape");
  await expect(question).toHaveCount(0);
  await expect(field).toHaveValue("Проба");
  await page.goBack();
  await expect(question).toHaveCount(1);
  // Вопрос не слышит нажатие в первые 350 мс: так на него не отвечает двойной щелчок.
  await page.waitForTimeout(400);
  await question.getByRole("button", { name: t.leaveTyped.yes }).click();
  await expect(windows).toHaveCount(0);
  await expect(current(page)).toHaveText(views.board);

  // Окно закрыли крестиком: 1 нажатие «Назад» возвращает прошлое представление.
  await page.getByRole("button", { name: t.deals.newLead }).first().click();
  await expect(windows).toHaveCount(1);
  await windows.getByRole("button", { name: t.close, exact: true }).click();
  await expect(windows).toHaveCount(0);
  await page.goBack();
  await expect(current(page)).toHaveText(views.list);

  await page.goForward();
  await expect(current(page)).toHaveText(views.board);
  await page.reload();
  await expect(page.locator(".shell")).toBeVisible();
  await expect(current(page)).toHaveText(views.board);

  await page.goBack();
  await expect(current(page)).toHaveText(views.list);
  await page.goBack();
  await expect(page).toHaveURL(/#\/my_day/);

  // Адрес с представлением, которого у роли нет: раздел открывается с первого.
  await page.goto("/#/clients/none");
  await page.reload();
  await expect(current(page)).toHaveText(views.list);
  await expect(page).toHaveURL(/#\/clients\/list$/);
});

const client = (id: number): Client => ({
  id,
  name: `Клиент ${id}`,
  city: "Алматы",
  activity: "",
  status: "active",
  status_text: "",
  contact_person: "",
  bin: "",
  address: "",
  email: "",
  site: "",
  note: "",
  manager_name: "",
  owner_name: "",
  last_contact_on: null,
  next_contact_on: null,
  next_step: "",
  task_status: "",
  mailing_consent: false,
  mailing_consent_at: null,
  contacts: [],
  lead: false,
  rhythm: null,
});

// Длинный список (D-252): менеджер раскрыл его, ушёл в другой раздел и вернулся. Раньше список
// начинался с начала, и человек искал свою строку заново.
test("«Назад» возвращает к той же строке длинного списка", async ({ page }) => {
  const TOTAL = 120;
  await page.route(/\/api\/v1\/clients\?/, async (route) => {
    const from = Number(new URL(route.request().url()).searchParams.get("offset") ?? 0);
    const items = Array.from({ length: Math.min(50, TOTAL - from) }, (_, i) =>
      client(from + i + 1),
    );
    await route.fulfill({
      json: { total: TOTAL, cities: [], managers: [], items } satisfies ClientPage,
    });
  });
  await page.goto("/#/clients/list");
  await page.locator("input[type=email]").fill("e2e-manager@example.kz");
  await page.locator("input[type=password]").fill(PASSWORD);
  await page.locator("button[type=submit]").click();
  await page.getByRole("button", { name: t.more, exact: true }).click();
  const row = page.locator("main .row").filter({ hasText: /Клиент 90(?!\d)/ });
  await row.scrollIntoViewIfNeeded();
  const place = () => row.evaluate((el) => Math.round(el.getBoundingClientRect().top));
  const before = await place();

  const bar = phone(page) ? ".tabbar" : ".rail .nav";
  await page.locator(`${bar} button[title="${sectionName("chat", "manager")}"]`).click();
  await expect(page).toHaveURL(/#\/chat/);
  await page.goBack();
  await expect(row).toBeInViewport();
  await expect.poll(place).toBe(before);
});
