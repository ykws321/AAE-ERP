// Выбор темы в профиле (D-176). Саму тему ставит public/theme.js: он грузится до приложения и
// даёт window.aaeTheme. Здесь только обёртка с типами: вторая реализация не нужна.
export const themeModes = ["system", "light", "dark"] as const;
export type ThemeMode = (typeof themeModes)[number];

declare global {
  interface Window {
    aaeTheme?: { mode: () => ThemeMode; set: (mode: ThemeMode) => void };
  }
}

export function themeMode(): ThemeMode {
  return window.aaeTheme?.mode() ?? "system";
}

export function setThemeMode(mode: ThemeMode): void {
  window.aaeTheme?.set(mode);
}
