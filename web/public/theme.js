// Тема экрана (D-176): «Системная», «Светлая» или «Тёмная».
// Браузер загружает файл до первой отрисовки, поэтому окно сразу открывается в нужной теме.
// Выбор хранит браузер этого устройства (ключ aae-theme). Профиль меняет тему через window.aaeTheme.
// Файл отдельный, а не встроенный в index.html: политика содержимого запускает только свои файлы.
(() => {
  const key = "aae-theme";
  const modes = ["system", "light", "dark"];
  const query = window.matchMedia?.("(prefers-color-scheme: dark)") ?? null;

  function stored() {
    try {
      const value = window.localStorage.getItem(key);
      return modes.includes(value) ? value : "system";
    } catch {
      return "system";
    }
  }

  let mode = stored();

  function apply() {
    const scheme = mode === "system" ? (query?.matches ? "dark" : "light") : mode;
    document.documentElement.dataset.theme = scheme;
    // Цвет строки состояния телефона: тег своей темы действует всегда, тег другой — никогда.
    for (const meta of document.querySelectorAll('meta[name="theme-color"]')) {
      // Атрибут, а не свойство meta.media: свойство есть не во всех браузерах.
      meta.dataset.scheme ??= (meta.getAttribute("media") ?? "").includes("dark") ? "dark" : "light";
      meta.setAttribute("media", meta.dataset.scheme === scheme ? "all" : "not all");
    }
  }

  function set(next) {
    mode = modes.includes(next) ? next : "system";
    try {
      if (mode === "system") window.localStorage.removeItem(key);
      else window.localStorage.setItem(key, mode);
    } catch {
      // Хранилище закрыто (частный режим): тема действует до перезагрузки.
    }
    apply();
  }

  // Человек сменил тему системы: окно в режиме «Системная» меняется сразу.
  query?.addEventListener?.("change", () => {
    if (mode === "system") apply();
  });

  window.aaeTheme = { mode: () => mode, set };
  apply();
})();
