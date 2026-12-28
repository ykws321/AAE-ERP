// @vitest-environment jsdom
// «Как подключить Instagram» (T104): шаги стоят там, где аккаунт добавляют, и ведут к форме.
import { act, createElement, Fragment } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import Numbers from "./sections/Numbers";
import { t } from "./strings";
import type { ChatChannels } from "./types";
import { SectionHead } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () => new Promise(() => undefined),
}));

const help = t.chat.instagramHelp;
let root: Root;
beforeEach(() => {
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
  HTMLDialogElement.prototype.showModal = function (this: HTMLDialogElement) {
    this.open = true;
  };
  document.body.innerHTML = '<div id="root"></div>';
  root = createRoot(document.getElementById("root")!);
});
afterEach(async () => {
  await act(async () => root.unmount());
  vi.unstubAllGlobals();
});

const press = (name: string) =>
  act(async () =>
    [...document.querySelectorAll("button")]
      .find((one) => one.textContent?.trim() === name || one.title === name)!
      .click(),
  );

test("из меню «Номеров» открывается страница, а с неё — форма аккаунта", async () => {
  const me = { id: 1, role: "sales_head", menu: ["chat"], actions: ["chat.numbers"] };
  const data = { items: [], people: [], modes: [], rules: [] } as unknown as ChatChannels;
  const props = { me: me as unknown as Me, data, onChange: () => undefined };
  // Кнопки раздела встают в его шапку.
  const page = createElement(
    Fragment,
    null,
    createElement(SectionHead),
    createElement(Numbers, props),
  );
  await act(async () => root.render(page));
  await press(t.shell.actions);
  await press(help.open);
  const window = document.querySelector("dialog")!;
  expect(window.querySelectorAll("ol li").length).toBe(help.steps.length);
  expect(window.querySelectorAll(".msg.in, .msg.out").length).toBe(2);
  const links = [...window.querySelectorAll("a")].map((one) => one.href);
  expect(
    links.every((href) => /^https:\/\/(developers|business)\.facebook\.com\//.test(href)),
  ).toBe(true);
  expect(links.length).toBe(2);
  await press(t.chat.addInstagram);
  expect(document.body.textContent).toContain(t.chat.instagramTitle);
  expect(document.body.textContent).not.toContain(help.stepsTitle);
});
