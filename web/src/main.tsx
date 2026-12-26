import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import "./theme.css";
import App from "./App";
import { watchFaults } from "./faults";

watchFaults();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// Служебный файл нужен, чтобы браузер разрешил установить приложение на компьютер и телефон.
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {
      // Без служебного файла приложение работает в браузере как обычный сайт.
    });
  });
}
