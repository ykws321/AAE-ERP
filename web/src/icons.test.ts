// 1 действие — 1 значок на всех экранах (T62, круг 71). «Проверить» стояло со стрелкой «вернуть»,
// «Настройки» — с 2 разными значками: человек ищет знакомый значок и не находит.
import { expect, test } from "vitest";
import { t } from "./strings";

const sources = import.meta.glob<string>(["./App.tsx", "./ui.tsx", "./sections/*.tsx"], {
  ...{ query: "?raw", import: "default", eager: true },
});

// «t.console.onec.off» → текст. Подпись-функция и сборная подпись не сравниваются.
function words(path: string): string {
  const [head, ...rest] = path.split(".");
  if (head !== "t") return "";
  let at: unknown = t;
  for (const key of rest) at = (at as Record<string, unknown> | undefined)?.[key];
  return typeof at === "string" ? at.replace(/\u00a0/g, " ") : "";
}

type Use = { text: string; icon: string; file: string };
export function uses(file: string, code: string): Use[] {
  const block = /import \{([^}]*)\} from "lucide-react"/.exec(code);
  if (!block) return [];
  const icons = block[1]
    .split(",")
    .map((name) => name.trim())
    .filter((name) => name && !name.startsWith("type "));
  const short = new Map(
    [...code.matchAll(/const (\w+) = (t(?:\.\w+)*);/g)].map((m) => [m[1], m[2]]),
  );
  const full = (label: string) => {
    const [head, ...rest] = label.split(".");
    return [short.get(head) ?? head, ...rest].join(".");
  };
  return icons.flatMap((icon) =>
    [
      new RegExp(`<${icon}\\b[^>]*/>\\s*(?:<span>)?\\{([\\w.]+)\\}`, "g"),
      new RegExp(`label: ([\\w.]+),\\s*icon: ${icon}\\b`, "g"),
      new RegExp(`aria-label=\\{([\\w.]+)\\}[^<]*>\\s*<${icon}\\b`, "g"),
    ].flatMap((shape) =>
      [...code.matchAll(shape)].map((m) => ({ text: words(full(m[1])), icon, file })),
    ),
  );
}

// 1 глагол — 1 значок. Здесь первое слово общее, а шаги разные: файл PDF и Excel, строка и группа,
// заказ и ответ, рассылка и агент. «Не» — начало разных слов.
const MANY = "Добавить Запустить Не Отменить Скачать Создать Сохранить Убрать".split(" ");
const byVerb = (all: Use[]) =>
  all
    .map((use) => ({ ...use, text: use.text.split(" ")[0] }))
    .filter((use) => !MANY.includes(use.text));

function clashes(all: Use[]): string[] {
  const byText = new Map<string, Set<string>>();
  for (const { text, icon } of all.filter((use) => use.text))
    byText.set(text, (byText.get(text) ?? new Set()).add(icon));
  return [...byText]
    .filter(([, icons]) => icons.size > 1)
    .map(([text, icons]) => `${text}: ${[...icons].sort().join(", ")}`);
}

test("сторож видит 2 значка у 1 подписи", () => {
  const head = (icon: string) => `import { ${icon} } from "lucide-react";\nconst s = t.site;\n`;
  const one = uses("a", `${head("Bell")}<Bell aria-hidden="true" />\n{s.leadsPoll}`);
  const two = uses("b", `${head("Undo2")}{ label: t.site.leadsPoll, icon: Undo2 }`);
  expect(one).toEqual([{ text: t.site.leadsPoll, icon: "Bell", file: "a" }]);
  expect(clashes([...one, ...two])).toEqual([`${t.site.leadsPoll}: Bell, Undo2`]);
});

test("у 1 подписи 1 значок", () => {
  const all = Object.entries(sources).flatMap(([file, code]) => uses(file, code));
  expect(all.filter((use) => use.text).length).toBeGreaterThan(120);
  expect(clashes(all)).toEqual([]);
  expect(clashes(byVerb(all))).toEqual([]);
  // Стрелка назад — «вернуть как было». «Проверить» и «Забрать заявки» — стрелки по кругу.
  const back = all.filter((use) => use.text && ["RotateCcw", "Undo2"].includes(use.icon));
  expect(back.length).toBeGreaterThan(2);
  expect(back.filter((use) => !/^(Вернуть|Не собран)/.test(use.text))).toEqual([]);
});
