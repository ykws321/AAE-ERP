// Виды раздела в каркасе (T49): раздел передаёт выбор вида стрелкой прямо в вызове useViews.
// Каркас хранит виды в состоянии, как App: прежний useViews давал цикл обновлений.
import { act, createElement, useCallback, useState } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test } from "vitest";
import { ViewsSlot, rowMark, useViews } from "./nav";
import type { SectionViews } from "./nav";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

afterEach(() => {
  document.body.innerHTML = "";
});

test("стрелка выбора вида не даёт цикла, выбор доходит до раздела", () => {
  const picked: string[] = [];
  let shell: SectionViews | null = null;
  let renders = 0;

  function Section() {
    const [view, setView] = useState("a");
    renders += 1;
    useViews(
      [
        { key: "a", label: "А" },
        { key: "b", label: "Б" },
      ],
      view,
      (key) => {
        picked.push(key);
        setView(key);
      },
    );
    return createElement("p", null, view);
  }

  // Предел 20 обновлений: цикл не вешает тест, а даёт падение на проверке числа.
  let sets = 0;
  function Shell() {
    const [views, setViews] = useState<SectionViews | null>(null);
    const put = useCallback((next: SectionViews | null) => {
      sets += 1;
      if (sets < 20) setViews(next);
    }, []);
    shell = views;
    return createElement(ViewsSlot.Provider, { value: put }, createElement(Section));
  }

  const box = document.createElement("div");
  document.body.append(box);
  const root = createRoot(box);
  act(() => root.render(createElement(Shell)));
  expect(sets).toBeLessThan(4);
  expect(renders).toBeLessThan(5);
  expect(shell).not.toBeNull();
  act(() => (shell as unknown as SectionViews).pick("b"));
  expect(picked).toEqual(["b"]);
  expect(box.textContent).toBe("b");
  expect((shell as unknown as SectionViews).current).toBe("b");
  act(() => root.unmount());
});

// Диалог читают из начального состояния: без нового ключа «Написать» из самих «Сообщений»
// (карточка справа, сделка, заказ) ничего не открывало (T62, круг 23).
test("«Сообщения» открывают названный диалог заново при каждой просьбе", () => {
  const app = import.meta.glob<string>("./App.tsx", {
    query: "?raw",
    import: "default",
    eager: true,
  })["./App.tsx"];
  expect(app).toMatch(/setChatStart\(\{ id: dialogId[^}]*\}\);\s*setChatTurn\(/);
  expect(app).toMatch(/<Chat\s+key=\{chatTurn\}/);
});

test("ряд капсул встаёт на выбранную, когда числа раздвинули его, а не на каждое число", () => {
  const row = (current: string, ...counts: (number | null)[]) =>
    rowMark({
      items: counts.map((count, at) => ({ key: String(at), label: "", count })),
      current,
      pick: () => undefined,
    });
  expect(row("1", null, null)).not.toBe(row("1", 2, 1));
  expect(row("1", 9, 1)).not.toBe(row("1", 10, 1));
  expect(row("1", 2, 1)).not.toBe(row("0", 2, 1));
  expect(row("1", 2, 1)).toBe(row("1", 3, 5));
});
