// @vitest-environment jsdom
// Длинный текст не режется молча (D-352, T62, круг 125). Поле с maxLength отбрасывало конец
// вставленного текста: в кампанию вставили 1200 знаков, клиенты получили бы обрывок.
import { act, createElement, useState } from "react";
import type { ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { t } from "./strings";
import { LongText } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const files = import.meta.glob("./**/*.tsx", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

let root: Root;
const sent = vi.fn();
beforeEach(() => {
  sent.mockClear();
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
});

function Form(props: { line?: boolean; children?: ReactNode }) {
  const [text, setText] = useState("");
  return createElement(
    "form",
    { onSubmit: (event: Event) => (event.preventDefault(), sent(text)) },
    createElement(LongText, {
      limit: 1000,
      line: props.line,
      value: text,
      onChange: (event) => setText(event.target.value),
    }),
    createElement("button", { type: "submit" }, "Отправить"),
  );
}
const field = () => document.querySelector<HTMLTextAreaElement>("textarea, input")!;
const put = (value: string) =>
  act(async () => {
    const kind = field() instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(kind.prototype, "value")!.set!.call(field(), value);
    field().dispatchEvent(new Event("input", { bubbles: true }));
  });
const mark = () => document.querySelector(".text-limit");
const send = () => act(async () => document.querySelector("button")!.click());

test.each([false, true])(
  "лишнее видно, а не срезано; отправки нет (1 строка: %s)",
  async (line) => {
    await act(async () => root.render(createElement(Form, { line })));
    expect(field().tagName).toBe(line ? "INPUT" : "TEXTAREA");
    expect(field().maxLength).toBe(-1);
    await put("я".repeat(799));
    expect(mark()).toBeNull();
    await put("я".repeat(800));
    expect(mark()!.textContent).toBe(t.chat.textCount(800, 1000));
    expect(field().getAttribute("aria-describedby")).toBe(mark()!.id);

    await put("я".repeat(1200));
    expect(field().value).toHaveLength(1200);
    expect(mark()!.classList.contains("over")).toBe(true);
    expect(mark()!.textContent).toContain(t.textOver(1000, 200));
    expect(field().getAttribute("aria-invalid")).toBe("true");
    expect(field().validationMessage).toBe(t.textOver(1000, 200));
    await send();
    expect(sent).not.toHaveBeenCalled();

    await put("я".repeat(1000));
    expect(mark()!.classList.contains("over")).toBe(false);
    expect(field().hasAttribute("aria-invalid")).toBe(false);
    await send();
    expect(sent).toHaveBeenCalledTimes(1);
  },
);

// Сервер считает знаки, а не пары кодов, и без пробелов по краям.
test("эмодзи — 1 знак, пробелы по краям не в счёт", async () => {
  await act(async () => root.render(createElement(Form)));
  await put(`${"я".repeat(990)}${"🍞".repeat(10)}  \n`);
  expect(field().value.length).toBeGreaterThan(1010);
  expect(mark()!.classList.contains("over")).toBe(false);
  await put(`${"я".repeat(990)}${"🍞".repeat(11)}`);
  expect(mark()!.textContent).toContain(t.textOver(1000, 1));
});

// Свои поля: у чата и «Сайта» счётчик рядом с полем, у заметки клиента предела на сервере нет.
const OWN = {
  "Composer.tsx": 2,
  "Site.tsx": 1,
  "ClientForm.tsx": 1,
  "LeadForm.tsx": 1,
  "ui.tsx": 1,
};
test("многострочное поле — LongText: предел виден, текст не срезан", () => {
  const plain: Record<string, number> = {};
  for (const [path, text] of Object.entries(files)) {
    const tags = text.match(/<textarea(?:[^>]|=>)*>/g) ?? [];
    expect(
      tags.filter((tag) => tag.includes("maxLength")),
      path,
    ).toEqual([]);
    if (tags.length > 0) plain[path.split("/").pop()!] = tags.length;
  }
  expect(plain).toEqual(OWN);
  const uses =
    Object.values(files)
      .join("\n")
      .match(/<LongText\b/g) ?? [];
  expect(uses.length).toBeGreaterThan(20);
});

// Короткое имя видно целиком. Пояснение, список городов и просьбу к черновику вставляют длинными.
test("поле в 1 строку на 200 знаков и больше — тоже LongText", () => {
  const cut: string[] = [];
  let seen = 0;
  for (const [path, text] of Object.entries(files))
    for (const [tag] of text.matchAll(/<input\b(?:[^>]|=>)*>/g)) {
      const max = /maxLength=\{(\w+)\}/.exec(tag)?.[1];
      if (!max) continue;
      seen += 1;
      if (!/^\d+$/.test(max) || Number(max) >= 200) cut.push(`${path}: ${max}`);
    }
  expect(cut).toEqual([]);
  expect(seen).toBeGreaterThan(5);
});
