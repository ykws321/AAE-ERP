import react from "@vitejs/plugin-react";
import { configDefaults, defineConfig } from "vitest/config";

// В разработке веб-приложение работает на порту 5173 и передаёт запросы серверу на порт 8000.
const backend = "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    // Пробы в браузере (e2e/*.spec.ts) запускает Playwright, не vitest.
    exclude: [...configDefaults.exclude, "e2e/**/*.spec.ts"],
  },
  server: {
    proxy: {
      "/api": backend,
      "/admin": backend,
      "/static": backend,
    },
  },
});
