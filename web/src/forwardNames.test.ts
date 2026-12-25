// Окно «Переслать»: собеседник без имени назван номером с пробелами, и номер стоит 1 раз
// (T62, круг 45). Окно собирало имя само: «77001112233» и под ним ещё раз «+77001112233».
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({ total: 0 }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () =>
    Promise.resolve({
      ...(net.total ? { total: net.total } : {}),
      items: [
        {
          ...{ id: 5, title: "77001112233", phone: "+77001112233", client: "+77001112233" },
          ...{ address: "", channel: "Продажи 1", is_personal: false },
        },
      ],
    }),
  postJson: () => Promise.resolve([{ dialog: 5, sent: 0, error: "no_access" }]),
}));

afterEach(() => {
  document.body.innerHTML = "";
});

test("номер читается с пробелами и стоит 1 раз: в списке и в отказе", async () => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  const { default: ForwardWindow } = await import("./sections/ForwardWindow");
  const root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () =>
    root.render(createElement(ForwardWindow, { messages: [1], onClose: () => undefined })),
  );
  const number = "+7\u00a0700\u00a0111\u00a022\u00a033";
  const row = document.querySelector("fieldset label")!;
  expect(row.textContent).toBe(`${number}Продажи 1`);
  await act(async () => row.querySelector("input")!.click());
  await act(async () =>
    document
      .querySelector("form")!
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );
  const failed = document.querySelector(".error")!.textContent;
  expect(failed).toContain(number);
  expect(failed).not.toContain(t.chat.forwardTitle);
  await act(async () => root.unmount());
});

test("диалогов больше, чем строк: окно зовёт уточнить поиск", async () => {
  Element.prototype.scrollIntoView = () => undefined;
  HTMLDialogElement.prototype.showModal = () => undefined;
  const { default: ForwardWindow } = await import("./sections/ForwardWindow");
  const root = createRoot(document.body.appendChild(document.createElement("div")));
  for (const total of [0, 1, 2]) {
    net.total = total;
    const props = { messages: [1], onClose: () => undefined, key: total };
    await act(async () => root.render(createElement(ForwardWindow, props)));
    const said = document.querySelector(".search-cut")?.textContent;
    expect(said).toBe(total > 1 ? t.lookup.cut : undefined);
  }
  await act(async () => root.unmount());
});
