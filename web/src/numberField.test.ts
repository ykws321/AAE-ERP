// Пустое число (T62, круг 103): «Набор не дольше, секунд» очистили, и CRM молча записала 0.
// Поле с числом обязано быть заполнено, или пустое в нём значит «без предела».
import { expect, test } from "vitest";

const files = import.meta.glob("./**/*.tsx", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

// Пустое поле здесь имеет смысл: предела или условия нет.
const BLANK = ["maxMessages", "volume", "reviews", "followers", "branches"];

function silent(source: string): string[] {
  const fields = source.match(/<input\b(?:=>|[^>])*?type="number"(?:=>|[^>])*?\/>/g) ?? [];
  return fields
    .filter((field) => !/\srequired\s/.test(field))
    .map((field) => /value=\{([\w.]+)\}/.exec(field)?.[1] ?? field);
}

test("сторож видит поле без required", () => {
  const field = (extra: string) =>
    `<input type="number" ${extra} value={gap} onChange={(event) => setGap(event.target.value)} />`;
  expect(silent(field("min={5}"))).toEqual(["gap"]);
  expect(silent(field("min={5} required"))).toEqual([]);
});

test("пустое число не сохраняется нулём", () => {
  const all = Object.values(files).join("\n");
  expect(all.match(/type="number"/g)).toHaveLength(18);
  expect(silent(all).sort()).toEqual([...BLANK].sort());
});
