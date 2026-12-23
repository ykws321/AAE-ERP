// Телефон (T62, круг 72). Нажатая кнопка оставалась закрашенной, как выбранная: наведения на
// сенсорном экране нет, и браузер держит его до следующего нажатия. iPhone делал ссылки из чисел.
import { expect, test } from "vitest";
import page from "../index.html?raw";

const sheets = Object.entries(
  import.meta.glob("./*.css", { eager: true, query: "?raw", import: "default" }),
) as [string, string][];

// Блоки «@media (hover: hover)» целиком: внутри них правила с 1 уровнем скобок.
const MOUSE = /@media \(hover: hover\) \{(?:[^{}]*\{[^{}]*\})*\s*\}/g;

test("вид под мышью действует только там, где есть мышь", () => {
  const all = sheets.map(([, css]) => css).join("\n");
  expect(all.match(/:hover/g)?.length ?? 0).toBeGreaterThan(25);
  const loose = all.replace(MOUSE, "").match(/[^\n]*:hover[^\n]*/g) ?? [];
  expect(loose).toEqual([]);
});

test("iPhone не делает ссылок из БИН, сумм и дат", () => {
  expect(page).toMatch(/<meta name="format-detection" content="telephone=no, date=no, email=no/);
});

test("поле даты на iPhone стоит как соседние поля", () => {
  const theme = sheets.find(([name]) => name.endsWith("theme.css"))![1];
  expect(theme).toMatch(
    /::-webkit-date-and-time-value \{\s*min-height: 1lh;\s*text-align: inherit;/,
  );
});
