// Меню у кнопки (S62): стоит в конце страницы, поверх колонок. Внутри колонки его закрывала
// колонка представлений, и пункт «Выйти» нельзя было нажать.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test } from "vitest";
import { t } from "./strings";
import { Flyout } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

afterEach(() => {
  document.body.innerHTML = "";
});

test("меню у кнопки стоит в конце страницы, а не внутри колонки", () => {
  const column = document.createElement("aside");
  const anchor = document.createElement("button");
  document.body.append(column, anchor);
  const root = createRoot(column);
  act(() => {
    root.render(
      createElement(
        Flyout,
        // Пункт меню идёт 3-м аргументом, как у JSX; свойства без него — по типу Flyout.
        { anchor, label: t.shell.account, onClose: () => {} } as unknown as Parameters<
          typeof Flyout
        >[0],
        createElement("button", { type: "button" }, t.logout),
      ),
    );
  });
  const menu = document.querySelector(".flyout");
  expect(menu).not.toBeNull();
  expect(column.contains(menu)).toBe(false);
  expect(menu?.parentElement).toBe(document.body);
  act(() => root.unmount());
});
