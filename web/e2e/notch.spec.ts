// Телефон боком (T62, круг 72): вырез экрана закрывал меню, заголовок окна и «Закрыть».
// Браузер подставляет поля выреза сам: Emulation.setSafeAreaInsetsOverride.
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { t } from "../src/strings";

const PASSWORD = process.env.E2E_PASSWORD ?? "Probe-E2e-2026";
// Обычный телефон открывает раскладку телефона, большой — раскладку компьютера.
const PHONES = [
  { width: 844, height: 390, notch: 47 },
  { width: 932, height: 430, notch: 59 },
];

// Кнопки, поля и заголовки, которые заходят под вырез. Фон и полосы идут до края нарочно.
const hidden = (page: Page, notch: number) =>
  page.evaluate((edge) => {
    const root = document.querySelector("dialog[open]") ?? document.body;
    const seen = [...root.querySelectorAll("button, input, select, a, h1, h2, b")].filter(
      (el) => el.getClientRects().length && !el.closest(".view-chips, .funnel, .steps"),
    );
    const under = seen.filter((el) => {
      const box = el.getBoundingClientRect();
      return box.left < edge - 0.5 || box.right > innerWidth - edge + 0.5;
    });
    return { seen: seen.length, under: under.map((el) => el.outerHTML.slice(0, 120)) };
  }, notch);

for (const { width, height, notch } of PHONES)
  test(`телефон боком ${width}×${height}: под вырезом ничего нет`, async ({ page }, info) => {
    test.skip(!info.project.name.startsWith("телефон"), "вырез есть только у телефона");
    await page.setViewportSize({ width, height });
    const cdp = await page.context().newCDPSession(page);
    const insets = { top: 0, right: notch, bottom: 21, left: notch };
    await cdp.send("Emulation.setSafeAreaInsetsOverride" as never, { insets } as never);
    await page.goto("/");
    await page.locator("input[type=email]").fill("e2e-manager@example.kz");
    await page.locator("input[type=password]").fill(PASSWORD);
    await page.locator("button[type=submit]").click();
    await expect(page.locator(".shell")).toBeVisible();
    const lead = page.getByRole("button", { name: t.deals.newLead }).first();
    await expect(lead).toBeVisible();
    const day = await hidden(page, notch);
    expect(day.seen).toBeGreaterThan(8);
    expect(day.under).toEqual([]);

    await lead.click();
    const form = page.locator("dialog[open]");
    await expect(form.locator("input").first()).toBeVisible();
    await form.evaluate((el) => Promise.all(el.getAnimations().map((move) => move.finished)));
    const card = await hidden(page, notch);
    expect(card.seen).toBeGreaterThan(4);
    expect(card.under).toEqual([]);
  });
