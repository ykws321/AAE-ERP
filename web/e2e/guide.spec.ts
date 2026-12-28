// Обучение при первом входе (T103, D-381) в настоящем браузере: новый человек видит его 1 раз,
// каждый шаг показывает на живое место и стоит целиком на экране. Пользователей создаёт
// ops/e2e_users.py, обучение у них пройдено: проба начинает его из профиля, как сотрудник.
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import { findable } from "../src/find";
import { guideSteps } from "../src/guide";
import { t } from "../src/strings";

const PASSWORD = process.env.E2E_PASSWORD ?? "Probe-E2e-2026";
// Роли без кода приложения: его шаг держит roles.spec.ts.
const ROLES = ["manager", "sales_head", "storekeeper", "accountant", "cashier"];

const card = (page: Page) => page.locator(".guide-card");

async function login(page: Page, role: string) {
  await page.goto("/");
  await page.locator("input[type=email]").fill(`e2e-${role.replace("_", "-")}@example.kz`);
  await page.locator("input[type=password]").fill(PASSWORD);
  await page.locator("button[type=submit]").click();
  await expect(page.locator(".shell")).toBeVisible();
}

async function again(page: Page) {
  // Прошлая проба упала на полпути: обучение открыто само и закрывает экран.
  const pause = card(page).getByRole("button", { name: t.guide.pause });
  if (await pause.count()) await pause.click();
  const bar = (page.viewportSize()?.width ?? 1440) < 861 ? ".topbar-actions" : ".rail .who";
  await page.locator(`${bar} button`).click();
  await page.getByRole("button", { name: t.shell.myProfile }).click();
  await page.getByRole("button", { name: t.guide.again }).click();
  await expect(card(page)).toBeVisible();
}

// Обучение кончилось, и сервер это записал: проба обновляет страницу быстрее человека.
async function finish(page: Page, state: string, press: () => Promise<void>) {
  const written = page.waitForResponse(
    (answer) =>
      answer.url().endsWith("/account/guide") &&
      (answer.request().postData() ?? "").includes(`"${state}"`),
  );
  await press();
  await written;
  await expect(card(page)).toHaveCount(0);
}

// Карточка целиком на экране, место шага подсвечено.
async function look(page: Page, target: string | undefined) {
  if (target) await expect(page.locator(".guide-spot:not(.none)")).toBeVisible();
  await expect
    .poll(() =>
      card(page).evaluate((box) => {
        const at = box.getBoundingClientRect();
        return at.left >= 0 && at.top >= 0 && at.right <= innerWidth && at.bottom <= innerHeight;
      }),
    )
    .toBe(true);
}

for (const role of ROLES) {
  test(`обучение: ${t.roles[role]}`, async ({ page }) => {
    const problems: string[] = [];
    page.on("pageerror", (error) => problems.push(error.message));
    let saved = 0;
    page.on("request", (request) => {
      if (request.url().endsWith("/account/guide")) saved += 1;
    });
    await login(page, role);
    await expect(card(page), "пройденное обучение само не идёт").toHaveCount(0);
    await again(page);
    const me = await (await page.request.get("/api/v1/me")).json();
    const steps = guideSteps("start", me);
    expect(steps.some((step) => step.key === "find")).toBe(findable(me.menu).length > 0);
    for (const [at, step] of steps.entries()) {
      await expect(card(page).locator("small")).toHaveText(t.guide.step(at + 1, steps.length));
      await look(page, step.target);
      if (step.section) await expect(page).toHaveURL(new RegExp(`#/${step.section}(/|$)`));
      // Обновили страницу на полпути: обучение продолжается с этого шага.
      if (at === 2) {
        await page.reload();
        await expect(card(page).locator("small")).toHaveText(t.guide.step(3, steps.length));
      }
      const next = () => card(page).locator("[data-next]").click();
      if (at < steps.length - 1) await next();
      else await finish(page, "done", next);
    }
    await page.reload();
    await expect(page.locator(".shell")).toBeVisible();
    await expect(card(page), "второй раз оно не приходит").toHaveCount(0);
    // Шаг пишется 1 раз: без этого предела он писался без остановки (урок 589).
    expect(saved).toBeLessThanOrEqual(steps.length + 4);
    expect(problems).toEqual([]);
  });
}

test("«Пропустить» закрывает обучение насовсем, крестик — до следующего раза", async ({ page }) => {
  await login(page, "manager");
  await again(page);
  await card(page).getByRole("button", { name: t.guide.pause }).click();
  await expect(card(page)).toHaveCount(0);
  await page.reload();
  await expect(card(page)).toBeVisible();
  await finish(page, "skipped", () =>
    card(page).getByRole("button", { name: t.guide.skip }).click(),
  );
  await page.reload();
  await expect(page.locator(".shell")).toBeVisible();
  await expect(card(page)).toHaveCount(0);
});
