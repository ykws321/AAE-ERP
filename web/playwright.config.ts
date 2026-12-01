// Сквозная проба в браузере (T04). Адрес системы: E2E_URL, по умолчанию стенд Docker на localhost.
// Локально: E2E_CHROME — путь к своему Chrome вместо браузера Playwright.
import { defineConfig } from "@playwright/test";

const chrome = process.env.E2E_CHROME;

export default defineConfig({
  testDir: "e2e",
  testMatch: "*.spec.ts",
  // Роли делят пользователей и шаг кода: пробы идут по очереди.
  workers: 1,
  fullyParallel: false,
  retries: 0,
  timeout: 120_000,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: process.env.E2E_URL ?? "http://localhost",
    locale: "ru-RU",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    serviceWorkers: "block",
    launchOptions: chrome ? { executablePath: chrome, args: ["--no-sandbox"] } : {},
  },
  projects: [
    {
      name: "компьютер, светлая тема",
      use: { viewport: { width: 1440, height: 900 }, colorScheme: "light" },
    },
    {
      name: "телефон, тёмная тема",
      use: { viewport: { width: 390, height: 844 }, colorScheme: "dark", deviceScaleFactor: 2 },
      dependencies: ["компьютер, светлая тема"],
    },
  ],
});
