// Карта «Шалфей» (D-149): контраст пар цвета в светлой и тёмной теме.
// Пара ниже порога — текст или метка плохо видны. Тест читает сам файл токенов.
import { describe, expect, test } from "vitest";
import css from "./theme.css?raw";
import page from "../index.html?raw";
import config from "../vite.config.ts?raw";
import manifest from "../public/manifest.webmanifest?raw";
import appCss from "./App.css?raw";
import sectionsCss from "./sections.css?raw";

function block(start: number): string {
  const open = css.indexOf("{", start);
  let depth = 0;
  for (let index = open; index < css.length; index += 1) {
    if (css[index] === "{") depth += 1;
    if (css[index] === "}") depth -= 1;
    if (depth === 0) return css.slice(open + 1, index);
  }
  throw new Error("theme.css: блок без конца");
}

function tokens(text: string): Record<string, string> {
  const found: Record<string, string> = {};
  for (const match of text.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})\s*;/gi)) {
    found[match[1]] = match[2].toLowerCase();
  }
  return found;
}

const light = tokens(block(css.indexOf(":root")));
const darkStart = css.indexOf(':root[data-theme="dark"]');
const dark = { ...light, ...tokens(block(darkStart)) };

function luminance(hex: string): number {
  const channel = (start: number) => {
    const value = parseInt(hex.slice(start, start + 2), 16) / 255;
    return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
}

export function contrast(first: string, second: string): number {
  const [high, low] = [luminance(first), luminance(second)].sort((a, b) => b - a);
  return (high + 0.05) / (low + 0.05);
}

// Текст — 4,5:1, основной текст — 7:1, метка и полоса — 3:1 (WCAG 2.2 AA).
const PAIRS: [string, string, number][] = [
  ["ink", "surface", 7],
  ["ink", "bg", 7],
  ["ink-2", "surface", 4.5],
  ["ink-2", "surface-2", 4.5],
  ["accent", "surface", 4.5],
  ["accent", "accent-soft", 4.5],
  ["accent-ink", "accent", 4.5],
  ["action-ink", "action", 4.5],
  ["danger", "danger-soft", 4.5],
  ["ok", "ok-soft", 4.5],
  ["warn", "warn-soft", 4.5],
  ["rail-ink", "rail", 4.5],
  ["rail-ink-on", "rail", 4.5],
  ["rail-mark", "rail", 3],
  ["cat-1", "surface", 3],
  ["cat-2", "surface", 3],
  ["cat-3", "surface", 3],
  ["cat-4", "surface", 3],
  // Рамка поля ввода — граница элемента управления: 3:1 (D-120, слабое зрение).
  ["field-line", "field-bg", 3],
  ["field-line", "surface", 3],
  ["field-line", "bg", 3],
];

describe.each([
  ["светлая", light],
  ["тёмная", dark],
])("тема %s", (_name, theme) => {
  test.each(PAIRS)("%s на %s: не меньше %s:1", (front, back, need) => {
    expect(theme[front], `токен --${front}`).toBeTruthy();
    expect(theme[back], `токен --${back}`).toBeTruthy();
    expect(contrast(theme[front], theme[back])).toBeGreaterThanOrEqual(need);
  });
});

test("контраст считается верно: чёрный на белом 21:1, цвет сам с собой 1:1", () => {
  expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 5);
  expect(contrast("#6941c6", "#6941c6")).toBe(1);
});

// Тон цвета по кругу HSL, в градусах.
function hue(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((start) => parseInt(hex.slice(start, start + 2), 16) / 255);
  const high = Math.max(r, g, b);
  const span = high - Math.min(r, g, b);
  if (span === 0) return 0;
  if (high === r) return (60 * ((g - b) / span) + 360) % 360;
  if (high === g) return 60 * ((b - r) / span) + 120;
  return 60 * ((r - g) / span) + 240;
}

test("тон считается верно: синий 240°, голубой 195°, аметист вне синего", () => {
  expect(hue("#0000ff")).toBe(240);
  expect(Math.round(hue("#38bdf8"))).toBe(198);
  expect(hue("#6941c6")).toBeGreaterThan(250);
});

// Метка 2 — спокойный синий по просьбе владельца 3 декабря 2026 (D-120): она вне этой проверки.
test("акцент и метки без синего, голубого и мятного тона (владелец, 2 декабря 2026)", () => {
  for (const theme of [light, dark]) {
    for (const name of ["accent", "rail-mark", "cat-1", "cat-3", "cat-4"]) {
      const tone = hue(theme[name]);
      // Мятный 140–180°, голубой и синий 180–250°.
      expect(tone >= 140 && tone <= 250, `--${name} ${theme[name]} ${tone.toFixed(0)}°`).toBe(
        false,
      );
    }
  }
});

// Колонка разделов — зелёный «Шалфей» в обеих темах (владелец, 4 декабря 2026, D-149).
test("колонка разделов зелёная, не графит", () => {
  for (const theme of [light, dark]) {
    const tone = hue(theme.rail);
    expect(tone >= 90 && tone <= 140, `--rail ${theme.rail} ${tone.toFixed(0)}°`).toBe(true);
  }
});

test("акцент без фиолетового тона (владелец, 3 декабря 2026)", () => {
  for (const theme of [light, dark]) {
    for (const name of ["accent", "rail-mark"]) {
      const tone = hue(theme[name]);
      expect(tone >= 250 && tone <= 330, `--${name} ${theme[name]} ${tone.toFixed(0)}°`).toBe(
        false,
      );
    }
  }
});

test("строка браузера и манифест берут фон --bg своей темы", () => {
  const meta = (scheme: string) =>
    new RegExp(
      `name="theme-color" content="(#[0-9a-f]{6})" media="\\(prefers-color-scheme: ${scheme}\\)"`,
      "i",
    ).exec(page)?.[1];
  expect(meta("light")).toBe(light.bg);
  expect(meta("dark")).toBe(dark.bg);
  const app = JSON.parse(manifest) as { theme_color: string; background_color: string };
  expect(app.theme_color).toBe(light.bg);
  expect(app.background_color).toBe(light.bg);
});

// Тему выбирает человек (D-176): тёмные токены стоят под :root[data-theme="dark"], а не под
// @media. Такое правило сильнее :root, поэтому позднее правило для токенов в @media или
// @supports тоже называет :root[data-theme], иначе тёмная тема его перекроет.
test("тёмная тема включается атрибутом data-theme, переопределения её не теряют", () => {
  expect(darkStart).toBeGreaterThan(0);
  expect(css).not.toMatch(/prefers-color-scheme/);
  expect(css).toMatch(/:root\[data-theme="light"\]\s*\{\s*color-scheme: light;/);
  expect(block(darkStart)).toMatch(/^\s*color-scheme: dark;/);
  const plain = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const later = plain.slice(plain.indexOf(':root[data-theme="dark"]'));
  const overrides = [...later.matchAll(/@(?:media|supports)[^{]*\{\s*([^{}]*:root[^{}]*)\{/g)];
  expect(overrides.length).toBeGreaterThanOrEqual(2);
  for (const [, selector] of overrides) {
    expect(selector, selector).toMatch(/:root\[data-theme\]/);
  }
});

test("index.html грузит theme.js до приложения, без встроенного скрипта", () => {
  const boot = page.indexOf('<script src="/theme.js"></script>');
  expect(boot).toBeGreaterThan(0);
  expect(boot).toBeLessThan(page.indexOf('src="/src/main.tsx"'));
  expect(boot).toBeLessThan(page.indexOf("</head>"));
  // Политика содержимого (ops/Caddyfile) запрещает встроенный скрипт: у каждого тега есть src.
  for (const [tag] of page.matchAll(/<script[^>]*>/g)) expect(tag).toMatch(/ src="/);
});

test("CRM не запустилась: страница говорит об этом без скрипта (T62, круг 109)", () => {
  const box = page.slice(page.indexOf('<div id="root">'), page.indexOf("/src/main.tsx"));
  expect(box).toContain('class="center start-late"');
  expect(box).toContain('<a class="link" href="/">Открыть снова</a>');
  // Версии в тексте — те, под которые собирают CRM.
  const target = config.match(/target: \[([^\]]+)\]/)![1];
  const from = (name: string) => target.match(new RegExp(`"${name}([\\d.]+)"`))![1];
  expect(box).toContain(`iOS&nbsp;${from("ios")} или новее`);
  expect(box).toContain(`Chrome&nbsp;${from("chrome")} или новее`);
  expect(from("ios")).toBe(from("safari"));
  // Обычный запуск короче: первые секунды текста не видно, потом он виден сам.
  expect(appCss).toMatch(
    /\.start-late \{[^}]*animation: start-late 1ms var\(--start-late\) backwards;/,
  );
  expect(appCss).toMatch(/@keyframes start-late \{\s*from \{\s*visibility: hidden;\s*\}\s*\}/);
  expect(css).toMatch(/--start-late: 8000ms;/);
});

test("метка 2 — спокойный синий: тон синего, не яркий (владелец, 3 декабря 2026)", () => {
  for (const theme of [light, dark]) {
    const tone = hue(theme["cat-2"]);
    expect(tone >= 200 && tone <= 230, `--cat-2 ${theme["cat-2"]} ${tone.toFixed(0)}°`).toBe(true);
    const [r, g, b] = [1, 3, 5].map((start) =>
      parseInt(theme["cat-2"].slice(start, start + 2), 16),
    );
    // Насыщенность HSL не выше 55 %: синий спокойный, не ядовитый.
    const high = Math.max(r, g, b) / 255;
    const low = Math.min(r, g, b) / 255;
    const saturation = (high - low) / (1 - Math.abs(high + low - 1));
    expect(saturation, `--cat-2 ${theme["cat-2"]}`).toBeLessThanOrEqual(0.55);
  }
});

// Правило CSS для поля ввода (input, select, textarea, строка сообщения) не ставит рамку --line:
// рамка поля — --field-line (D-120).
function fieldRulesWithLightBorder(text: string): string[] {
  const plain = text.replace(/\/\*[\s\S]*?\*\//g, "");
  const found: string[] = [];
  for (const match of plain.matchAll(/([^{};]+)\{([^{}]*)\}/g)) {
    const selector = match[1].trim().replace(/\s+/g, " ");
    const field = /(^|[\s,>+~(])(input|select|textarea)\b|\.composer-pill\b/.test(selector);
    if (field && /border[^:;]*:[^;]*var\(--line\)/.test(match[2])) found.push(selector);
  }
  return found;
}

test("проверка рамки поля ловит --line и не трогает рамку --field-line", () => {
  expect(fieldRulesWithLightBorder(".a input { border: 1px solid var(--line); }")).toEqual([
    ".a input",
  ]);
  expect(fieldRulesWithLightBorder(".a input { border: 1px solid var(--field-line); }")).toEqual(
    [],
  );
  expect(fieldRulesWithLightBorder(".selection { border: 1px solid var(--line); }")).toEqual([]);
});

test("рамка полей ввода — --field-line во всех правилах", () => {
  // Пустой текст дал бы ложный успех: vitest отдаёт CSS пустым, если файла нет в css.include.
  expect(appCss.length).toBeGreaterThan(1000);
  expect(sectionsCss.length).toBeGreaterThan(10000);
  expect([...fieldRulesWithLightBorder(appCss), ...fieldRulesWithLightBorder(sectionsCss)]).toEqual(
    [],
  );
});

// Сетка с колонками «не уже N px» на узком телефоне выталкивает карточку за правый край.
// Поэтому ширина колонки пишется minmax(min(Npx, 100%), 1fr) (T62, круг 20).
function rigidGrids(text: string): string[] {
  return [...text.matchAll(/repeat\(\s*auto-(?:fill|fit)\s*,\s*minmax\(\s*([^,]+),/g)]
    .map((match) => match[1].trim())
    .filter((width) => !width.startsWith("min("));
}

test("проверка сеток ловит жёсткую ширину колонки и пропускает min()", () => {
  expect(rigidGrids("repeat(auto-fill, minmax(280px, 1fr))")).toEqual(["280px"]);
  expect(rigidGrids("repeat(\n  auto-fit,\n  minmax(\n 200px, 1fr))")).toEqual(["200px"]);
  expect(rigidGrids("repeat(auto-fill, minmax(min(280px, 100%), 1fr))")).toEqual([]);
});

test("карточки в сетке не выходят за край узкого экрана", () => {
  expect([...sectionsCss.matchAll(/auto-(fill|fit)/g)].length).toBeGreaterThan(10);
  expect([...rigidGrids(appCss), ...rigidGrids(sectionsCss)]).toEqual([]);
});

// Строка с min-height в сетке с max-height сжимается до него: названия ложились друг на друга.
test("список с пределом высоты прокручивается, а не сжимает строки", () => {
  const rules = [
    ...`${appCss}\n${sectionsCss}`
      .replace(/\/\*[\s\S]*?\*\//g, "")
      .matchAll(/([^{}]+)\{([^{}]*)\}/g),
  ];
  const names = (selector: string) => selector.split(",").map((part) => part.trim());
  const firm = new Set(
    rules
      .filter((rule) => /grid-auto-rows: max-content/.test(rule[2]))
      .flatMap((rule) => names(rule[1])),
  );
  const boxes = rules
    .filter((rule) => /max-height: (?!none)/.test(rule[2]) && /overflow(-y)?: auto/.test(rule[2]))
    .flatMap((rule) => names(rule[1]));
  // Таблица и текст скилла — не сетка строк. Меню сообщения на телефоне — тот же .msg-menu.
  const plain = [".report-table-wrap", ".skill-text", ".msg-menu.out", ".msg-menu.up"];
  expect(boxes.length).toBeGreaterThan(8);
  expect(boxes.filter((box) => !firm.has(box) && !plain.includes(box))).toEqual([]);
});

test("значок приложения указан для браузера и для iPhone (D-122)", () => {
  expect(page).toContain('<link rel="icon" type="image/png" href="/icon-192.png" />');
  expect(page).toContain('<link rel="apple-touch-icon" href="/icon-192.png" />');
  const app = JSON.parse(manifest) as { icons: { src: string; sizes: string; purpose?: string }[] };
  expect(app.icons.map((icon) => [icon.src, icon.sizes, icon.purpose ?? "any"].join(" "))).toEqual([
    "/icon-192.png 192x192 any",
    "/icon-512.png 512x512 any",
    // Android режет значок кругом: без этого файла он кладёт квадрат на белый круг (T62).
    "/icon-maskable-512.png 512x512 maskable",
  ]);
});

test("iPhone боком не меняет размер текста сам", () => {
  expect(css).toMatch(/html \{\s*-webkit-text-size-adjust: 100%;/);
});

// Печать (D-214): на белой бумаге тёмная тема давала бледно-серые цифры.
test("тёмные токены действуют только на экране, печать светлая", () => {
  const plain = css.replace(/\/\*[\s\S]*?\*\//g, "");
  expect(plain).toMatch(/@media screen \{\s*:root\[data-theme="dark"\]/);
  expect(plain).toMatch(/@media print \{\s*:root,\s*:root\[data-theme\] \{\s*color-scheme: light;/);
});

// Черта под последней строкой и граница следующей части рядом читались как пустая строка.
test("над границей карточки и части нет второй черты", () => {
  const drops = (rule: string) =>
    new RegExp(`${rule.replace(/[.()]/g, "\\$&")} \\{[^}]*border-bottom: 0;`).test(sectionsCss);
  const row = ".price-card:not(:last-child) .report-table tbody tr:last-child";
  expect(sectionsCss).toContain(`${row},\n`); // телефон: черта у строки
  expect(drops(`${row} > td`)).toBe(true); // компьютер: черта у ячейки
  expect(drops(".site-rows > .site-row-form:last-child")).toBe(true);
  expect(drops(".site-rows > .site-row-form")).toBe(false);
});

// Высокий контраст Windows снимает фон и тень (T62, круг 57): выбранный раздел, главная кнопка и край
// окна пропадали. Правила стоят до стилей экранов, поэтому граница кнопки и окна — с !important.
test("высокий контраст: выбранное, главная кнопка, окно и полосы видны без фона", () => {
  const block = /@media \(forced-colors: active\) \{([\s\S]*?)\n\}/
    .exec(css)![1]
    .replace(/\s+/g, " ");
  expect(block).toMatch(
    /aria-current[^{]*aria-pressed="true"[^{]*aria-checked="true"[^{]*:not\( ?:focus-visible ?\) \{ outline: 2px solid Highlight/,
  );
  expect(block).toContain(".primary { border: 1px solid ButtonText !important; }");
  expect(block).toContain("dialog { border: 1px solid CanvasText !important; }");
  // Предупреждение без фона читалось как обычный текст, список выбора терял стрелку (круг 110).
  expect(block).toMatch(/\.alert-line, [^{]*\.notice-warn[^{]*\{ border: 1px solid CanvasText/);
  expect(block).toMatch(/select:not[^{]*\{ appearance: auto !important; \}/);
  expect(block).toMatch(
    /\.stage-strip > i, [^{]*\.report-bar-track > i[^{]*\{ forced-color-adjust: none; \}/,
  );
});

// Браузер красит ссылку сам: синим, а открытую — фиолетовым, и на тёмной теме её не видно (круг 110).
test("ссылка без своего стиля — цвета CRM", () => {
  expect(css).toMatch(/:where\(a\) \{\s*color: var\(--accent\);\s*\}/);
});
