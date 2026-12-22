// Сквозная проба сайта в настоящем браузере (W05): ключ сайта в консоли, адрес сайта,
// правка черновика, предпросмотр, публикация, заявка с сайта в CRM.
// Нужны 2 адреса: CRM (E2E_URL) и сайт (E2E_SITE_URL, например wrangler dev на :8787).
// Ключ сайта (E2E_SITE_KEY) равен секрету SITE_KEY сайта. Без E2E_SITE_URL проба не идёт.
// Запуск: --project "компьютер, светлая тема". Снимки сами ставят размер экрана и тему.
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { sectionName, t } from "../src/strings";
import { codeAt, freshCode, knownSecret, remember, stepNow } from "./totp";

const SITE = process.env.E2E_SITE_URL ?? "";
const SITE_KEY = process.env.E2E_SITE_KEY ?? "";
const PASSWORD = process.env.E2E_PASSWORD ?? "Probe-E2e-2026";
const EMAIL = "e2e-platform-owner@example.kz";
// Новый телефон в каждой пробе: проба видит, что публикация изменила сайт.
const PHONE = `+7 727 ${String(Date.now()).slice(-3)} 00 00`;
const LEAD_PHONE = "+7 701 555 44 33";
const s = t.site;

test.skip(!SITE || !SITE_KEY, "нет E2E_SITE_URL и E2E_SITE_KEY: сайт не запущен");

async function login(page: Page) {
  await page.goto("/");
  await page.locator("input[type=email]").fill(EMAIL);
  await page.locator("input[type=password]").fill(PASSWORD);
  await page.locator("button[type=submit]").click();
  await expect(page.locator(".shell, .code-input, .code-gate").first()).toBeVisible();
  if (await page.locator(".code-gate").isVisible()) {
    await page.getByRole("button", { name: t.secondFactor.showQr }).click();
    const secret = (await page.locator(".code-secret").innerText()).replace(/\s/g, "");
    const step = stepNow();
    remember(EMAIL, secret, step);
    await page.locator(".code-input").fill(codeAt(secret, step));
    await page.getByRole("button", { name: t.secondFactor.confirm }).click();
  } else if (await page.locator(".code-input").isVisible()) {
    expect(knownSecret(EMAIL), "ключ кода из первой настройки").toBeTruthy();
    await page.locator(".code-input").fill(await freshCode(EMAIL));
    await page.locator("button[type=submit]").click();
  }
  await expect(page.locator(".shell")).toBeVisible();
}

async function openSection(page: Page, code: string) {
  const label = sectionName(code, "platform_owner");
  const button = page.locator(`.rail .nav > button[title="${label}"]:not([data-group])`);
  if (await button.count()) {
    await button.click();
  } else {
    // Раздел в группе колонки (D-166): «Сайт» — в «Маркетинге», консоль — в «Управлении».
    const group = code === "site" ? "growth" : "admin";
    await page.locator(`.rail .nav > button[data-group="${group}"]`).click();
    await page.locator(".flyout button", { hasText: label }).click();
  }
  await expect(page.locator("main.page h1")).toHaveCount(1);
}

async function openView(page: Page, label: string) {
  await page.locator(".view-list button", { hasText: label }).click();
  await expect(page.locator("main.page h1")).toHaveText(label);
}

test("сайт: ключ, адрес, черновик, предпросмотр, публикация, заявка", async ({ page, context }) => {
  const failures: string[] = [];
  page.on("pageerror", (error) => failures.push(error.message));
  page.on("response", (response) => {
    if (new URL(response.url()).pathname.startsWith("/api/") && response.status() >= 500) {
      failures.push(`${response.status()} ${response.url()}`);
    }
  });
  await login(page);

  // Ключ сайта задаёт владелец платформы в консоли. Значение на экран не выходит.
  await openSection(page, "console");
  await openView(page, t.console.views.keys);
  const row = page.locator(".keys li", { hasText: t.secretNames.site_key });
  await row.getByRole("button").first().click();
  await page.locator("dialog input[type=password]").fill(SITE_KEY);
  await page.locator("dialog button[type=submit]").click();
  await expect(row).not.toContainText(SITE_KEY);

  // Адрес сайта: настройки раздела «Сайт».
  await openSection(page, "site");
  await openView(page, s.tabSettings);
  await page.getByLabel(s.url).fill(SITE);
  await page.getByRole("button", { name: s.saveSettings }).click();
  await expect(page.getByText(s.keySet)).toBeVisible();

  // Черновик: макет «По задаче» и телефон. Сайт до публикации не меняется.
  await openView(page, s.tabMain);
  await page.getByRole("radio", { name: new RegExp(s.layouts.task.name) }).click();
  await page.getByLabel(t.siteContacts.phone).fill(PHONE);
  await page.getByRole("button", { name: s.save, exact: true }).click();
  await expect(page.getByText(s.saved)).toBeVisible();
  const before = await page.request.get(`${SITE}/`);
  expect(await before.text()).not.toContain(PHONE);

  // Предпросмотр: ссылка открывает черновик на сайте.
  await page.getByRole("button", { name: s.preview }).click();
  const link = page.getByRole("link", { name: s.previewTask });
  await expect(link).toBeVisible();
  const preview = await context.newPage();
  await preview.goto((await link.getAttribute("href")) ?? "");
  await expect(preview.locator("body")).toHaveAttribute("data-layout", "task");
  await expect(preview.locator(".preview-bar")).toBeVisible();
  await expect(preview.locator("a[data-c=phone]")).toHaveText(PHONE);
  await preview.close();

  // Публикация: версия на сайте и в истории версий.
  await page.locator(".head-actions").getByRole("button", { name: s.publish }).click();
  await page.locator("dialog").getByLabel(s.publishNote).fill("Проба: телефон и макет");
  await page.locator("dialog button[type=submit]").click();
  await expect(page.getByText(s.published)).toBeVisible();
  const site = await context.newPage();
  await site.goto(`${SITE}/`);
  await expect(site.locator("body")).toHaveAttribute("data-layout", "task");
  await expect(site.locator("a[data-c=phone]")).toHaveText(PHONE);

  // Заявка с сайта: форма на сайте, затем «Забрать заявки сейчас» в CRM.
  type Lead = { AAELead: { open: (ids: string[]) => void } };
  await site.evaluate(() => (window as unknown as Lead).AAELead.open(["apple"]));
  await site.locator("input[name=phone]").fill(LEAD_PHONE);
  await site.locator("input[name=company]").fill("Пекарня Проба");
  await site.locator(".lead__go[type=submit]").click();
  await expect(site.locator(".lead__done")).toBeVisible();
  await site.close();
  await openView(page, s.tabLeads);
  await page.getByRole("button", { name: s.leadsPoll }).click();
  await expect(page.locator(".site-asks li", { hasText: "Пекарня Проба" }).first()).toBeVisible();
  expect(failures).toEqual([]);
});

// 4 снимка раздела: телефон и компьютер, светлая и тёмная тема.
for (const [name, width, height, scheme] of [
  ["computer-light", 1440, 900, "light"],
  ["computer-dark", 1440, 900, "dark"],
  ["phone-light", 390, 844, "light"],
  ["phone-dark", 390, 844, "dark"],
] as const) {
  test(`сайт: снимок ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.emulateMedia({ colorScheme: scheme });
    await login(page);
    const label = sectionName("site", "platform_owner");
    if (width > 700) {
      await openSection(page, "site");
    } else if (await page.locator(`.tabbar button[title="${label}"]`).count()) {
      await page.locator(`.tabbar button[title="${label}"]`).click();
    } else {
      await page.locator(".tabbar button[aria-haspopup]").click();
      await page.locator(`.more-grid button[title="${label}"]`).click();
    }
    await expect(page.locator(".site-part").first()).toBeVisible();
    await page.screenshot({ path: `test-results/site-${name}.png`, fullPage: false });
    // Форма товара: фото, поля, связь с 1С.
    const views = page.locator(width > 700 ? ".view-list button" : ".view-chips button");
    await views.filter({ hasText: s.tabProducts }).click();
    await page.locator(".site-product").first().click();
    await expect(page.locator(".site-form")).toBeVisible();
    await page.locator(".site-form").scrollIntoViewIfNeeded();
    await page.screenshot({ path: `test-results/site-${name}-product.png`, fullPage: false });
  });
}
