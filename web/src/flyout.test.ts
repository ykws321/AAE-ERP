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

// Кнопка 100×40 в точке (400, 600), экран jsdom 1024×768, меню без размера.
function placeOf(className: string, areaLeft = 0) {
  const holder = document.createElement("main");
  holder.className = className;
  holder.getBoundingClientRect = () => new DOMRect(areaLeft, 0, 600, 768);
  const anchor = document.createElement("button");
  anchor.getBoundingClientRect = () => new DOMRect(400, 600, 100, 40);
  holder.append(anchor);
  document.body.append(holder);
  const root = createRoot(document.createElement("div"));
  act(() => {
    root.render(
      createElement(Flyout, {
        anchor,
        label: t.shell.actions,
        onClose: () => {},
      } as unknown as Parameters<typeof Flyout>[0]),
    );
  });
  const { left, top } = document.querySelector<HTMLElement>(".flyout")!.style;
  act(() => root.unmount());
  return [left, top];
}

test("у колонки разделов меню стоит справа, у других кнопок — под кнопкой", () => {
  expect(placeOf("rail")).toEqual(["508px", "600px"]);
  expect(placeOf("order-actions")).toEqual(["500px", "648px"]);
});

test("кнопка у левого края раздела: меню встаёт по её левому краю и не заходит на колонку", () => {
  expect(placeOf("toolbar", 496)).toEqual(["400px", "648px"]);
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
