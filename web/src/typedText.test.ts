// Круг 119 (T62): текст формы на странице ждёт возвращения — урок агента, представление, просьба
// агенту сайта.
import { act, createElement, useEffect } from "react";
import type { ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useTypedText } from "./hooks";
import { forgetTyped, typedAnywhere } from "./typed";
import agentCode from "./sections/Agent.tsx?raw";
import consoleCode from "./sections/Console.tsx?raw";
import siteCode from "./sections/Site.tsx?raw";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
const form = { put: (_text: string | null): void => undefined };
const put = (text: string | null) => form.put(text);
const show = (node: ReactNode) => act(async () => root.render(node));
const text = () => document.querySelector("output")!.textContent;

function Form(props: { name: string; saved: string }) {
  const [value, set] = useTypedText(props.name, props.saved);
  useEffect(() => {
    form.put = set;
  });
  return createElement("output", null, value);
}
const open = (saved = "было", name = "a") => show(createElement(Form, { name, saved }));

beforeEach(() => {
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  forgetTyped();
  vi.unstubAllGlobals();
});

it("ушёл и вернулся — набранное на месте, у другой формы своё", async () => {
  await open();
  expect([text(), typedAnywhere()]).toEqual(["было", false]);
  await act(async () => put("новое"));
  expect([text(), typedAnywhere()]).toEqual(["новое", true]);
  await show(null);
  await open();
  expect(text()).toBe("новое");
  await show(null);
  await open("другое", "b");
  expect(text()).toBe("другое");
});

it("записали, отменили или вернули прежнее — держать нечего", async () => {
  await open();
  for (const end of [null, "было"]) {
    await act(async () => put("новое"));
    await act(async () => put(end));
    expect([text(), typedAnywhere()]).toEqual(["было", false]);
  }
  // Стёртый текст — тоже правка, а запись с сервера видна, пока её не правили.
  await act(async () => put(""));
  expect([text(), typedAnywhere()]).toEqual(["", true]);
  await act(async () => put(null));
  await open("с сервера");
  expect(text()).toBe("с сервера");
});

it("3 формы на странице хранят текст так", () => {
  for (const code of [agentCode, consoleCode, siteCode]) {
    expect(code.match(/= useTypedText\(/g)).toHaveLength(1);
    // После записи набранное забывают.
    expect(code).toMatch(/set(Text|Intro)\(null\)/);
  }
});
