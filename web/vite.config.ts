import react from "@vitejs/plugin-react";
import { configDefaults, defineConfig } from "vitest/config";

// В разработке веб-приложение работает на порту 5173 и передаёт запросы серверу на порт 8000.
const backend = "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  // С какой версии браузера работает CRM. Её называет index.html тем, у кого CRM не запустилась
  // (T62, круг 109): поднимаешь здесь — поправь текст там.
  build: { target: ["chrome111", "edge111", "firefox114", "safari16.4", "ios16.4"] },
  test: {
    environment: "jsdom",
    // Пробы в браузере (e2e/*.spec.ts) запускает Playwright, не vitest.
    exclude: [...configDefaults.exclude, "e2e/**/*.spec.ts"],
    // Тест карты цвета читает theme.css, App.css и sections.css как текст (theme.test.ts).
    // Без этого vitest отдаёт пустой CSS, и проверка правил CSS проходит впустую.
    css: { include: [/theme\.css/, /App\.css/, /sections\.css/] },
    // Часы проб стоят на полудне 22.12.2026 в Алматы. Без этого проба, которая мотает время на
    // 10 минут, перед полуночью переходила в новый день и падала (T62, круг 67).
    fakeTimers: { now: Date.UTC(2026, 11, 22, 7) },
  },
  server: {
    proxy: {
      "/api": backend,
      "/admin": backend,
      "/static": backend,
    },
  },
});
