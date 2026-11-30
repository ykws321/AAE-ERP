import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// В разработке веб-приложение работает на порту 5173 и передаёт запросы серверу на порт 8000.
const backend = "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
  },
  server: {
    proxy: {
      "/api": backend,
      "/admin": backend,
      "/static": backend,
    },
  },
});
