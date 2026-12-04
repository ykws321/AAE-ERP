// Снимки каркаса для проверки: node shots.mjs <out-dir> <name> <width> <height> <scheme> <wide> <section...>
import { chromium } from "playwright";

const [out, name, width, height, scheme, wide, ...sections] = process.argv.slice(2);
const base = "http://127.0.0.1:5173";
const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: Number(width), height: Number(height) },
  colorScheme: scheme,
  deviceScaleFactor: 1,
});
const page = await context.newPage();
await page.goto(base);
await page.evaluate(async (wideOn) => {
  localStorage.setItem("aae.rail.open", wideOn === "1" ? "1" : "0");
  await fetch("/api/auth/csrf");
  const token = document.cookie.match(/csrftoken=([^;]+)/)[1];
  await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRFToken": token },
    body: JSON.stringify({ email: "e2e-platform-owner@example.kz", password: "Shell-Dev-2026" }),
  });
}, wide);
await page.reload();
await page.waitForSelector(".shell");
for (const title of sections) {
  if (title === "-") {
    await page.waitForTimeout(800);
    await page.screenshot({ path: `${out}/${name}-start.png` });
    continue;
  }
  const direct = page.locator(`.rail .nav button[title="${title}"]:not([data-group])`);
  if (await direct.count() && await direct.first().isVisible()) {
    await direct.first().click();
  } else if (await page.locator(`.tabbar button[title="${title}"]`).count()) {
    await page.locator(`.tabbar button[title="${title}"]`).click();
  } else if (Number(width) < 861) {
    await page.locator(".tabbar button[aria-haspopup]").click();
    await page.locator(`.more-grid button[title="${title}"]`).click();
  } else {
    for (const group of await page.locator(".rail .nav button[data-group]").all()) {
      await group.click();
      const item = page.locator(".flyout button, .rail-group button:not(.rail-group-head)", { hasText: title });
      if (await item.count()) {
        await item.first().click();
        break;
      }
      await page.keyboard.press("Escape");
    }
  }
  await page.waitForTimeout(1200);
  await page.screenshot({ path: `${out}/${name}-${title}.png` });
}
await browser.close();
