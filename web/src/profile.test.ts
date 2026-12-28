// @vitest-environment jsdom
// «Профиль» (T62, круг 79). Окно называло человека почтой, а имени, которое видят коллеги, не было.
// 2 формы редких дел стояли первыми: до «Второго фактора» и входов телефон листали 2 экрана.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Me } from "./api";
import { DOT } from "./format";
import Profile from "./sections/Profile";
import { t } from "./strings";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const net = vi.hoisted(() => ({ posts: [] as [string, unknown][] }));
vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  getJson: () => new Promise(() => undefined),
  postJson: (path: string, body: unknown) => {
    net.posts.push([path, body]);
    return Promise.resolve({ email: "new@example.kz" });
  },
}));

let root: Root;
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = () => undefined;
  Element.prototype.scrollIntoView = () => undefined;
  net.posts = [];
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

const show = (more: Partial<Me>) =>
  act(async () => {
    const me = {
      ...{ email: "a@example.kz", first_name: "Асель", last_name: "Проба", role: "manager" },
      ...{ menu: [], actions: [], second_factor: false, second_factor_required: false, ...more },
    } as unknown as Me;
    const quiet = () => undefined;
    root.render(
      createElement(Profile, { me, onClose: quiet, onEmail: quiet, onMe: quiet, onGuide: quiet }),
    );
  });
const who = () => document.querySelector(".who-card")!;

test("окно называет человека по имени, затем почта и роль", async () => {
  await show({});
  expect(who().querySelector("b")!.textContent).toBe("Асель Проба");
  expect(who().querySelector("span")!.textContent).toBe(`a@example.kz${DOT}${t.roles.manager}`);
  expect(who().textContent).toContain(t.profile.nameHint);
});

test("имени нет: почта стоит 1 раз; директору подсказка об имени не нужна", async () => {
  await show({ first_name: "", last_name: "", role: "director" });
  expect(who().querySelector("b")!.textContent).toBe("a@example.kz");
  expect(who().querySelector("span")!.textContent).toBe(t.roles.director);
  expect(who().textContent).not.toContain(t.profile.nameHint);
});

test("формы пароля и почты закрыты, а открытая работает", async () => {
  await show({});
  const folds = [...document.querySelectorAll<HTMLDetailsElement>("details.fold")];
  expect(folds.map((one) => one.querySelector("summary")!.textContent)).toEqual([
    t.profile.changePassword,
    t.profile.changeEmail,
  ]);
  expect(folds.some((one) => one.open)).toBe(false);
  await act(async () => {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    ["old-password-1", "new-password-1", "new-password-1"].forEach((value, at) => {
      const field = folds[0].querySelectorAll("input")[at];
      set.call(field, value);
      field.dispatchEvent(new Event("input", { bubbles: true }));
    });
  });
  await act(async () => folds[0].querySelector("form")!.requestSubmit());
  expect(net.posts).toEqual([
    ["/api/v1/account/password", { current: "old-password-1", new: "new-password-1" }],
  ]);
  expect(folds[0].textContent).toContain(t.profile.passwordChanged);
});
