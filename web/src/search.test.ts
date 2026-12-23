// Подбор товара и клиента в форме (T62, круг 38): поле говорит, что ищет, что ничего нет
// и что связь подвела. Ошибка связи не выдаётся за «не найден».
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError } from "./api";
import { useSearch } from "./hooks";
import { t } from "./strings";
import { SearchNote } from "./ui";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

type Ask = { q: string; answer: (rows: string[]) => void; fail: () => void };
let asks: Ask[] = [];
let root: Root;

type Props = { text: string; only?: string; taken?: string[] };
function Pick({ text, only = "", taken = [] }: Props) {
  const search = useSearch(
    text,
    (q) =>
      new Promise<string[]>((done, wrong) =>
        asks.push({
          q: q + only,
          answer: done,
          fail: () => wrong(new ApiError(400, "bad_request")),
        }),
      ),
    only,
  );
  const offer = search.rows.filter((row) => !taken.includes(row));
  return createElement(
    "div",
    null,
    createElement(SearchNote, { search, none: "нет такого", left: offer.length }),
    offer.map((row) => createElement("b", { key: row }, row)),
  );
}

beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  vi.useFakeTimers();
  asks = [];
  root = createRoot(document.body.appendChild(document.createElement("div")));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.innerHTML = "";
  vi.useRealTimers();
});

const type = (text: string, more: { only?: string; taken?: string[] } = {}) =>
  act(async () => root.render(createElement(Pick, { text, ...more })));
const pause = (ms = 300) => act(async () => vi.advanceTimersByTime(ms));
const answer = (rows: string[]) => act(async () => asks.at(-1)!.answer(rows));
const seen = () => document.body.textContent;

test("поиск начинается со 2-го знака", async () => {
  await type("м");
  await pause();
  expect(asks).toHaveLength(0);
  expect(seen()).toBe("");
});

test("пока ответа нет, поле говорит «Поиск…», потом показывает строки", async () => {
  await type("мак");
  expect(seen()).toBe(t.lookup.busy);
  await pause();
  expect(asks.map((ask) => ask.q)).toEqual(["мак"]);
  expect(seen()).toBe(t.lookup.busy);
  await answer(["Мак голубой"]);
  expect(seen()).toBe("Мак голубой");
});

test("пустой ответ — «не найден», ошибка связи — ошибка", async () => {
  await type("мак");
  await pause();
  await answer([]);
  expect(seen()).toBe("нет такого");
  await type("мука");
  expect(seen()).toBe(t.lookup.busy);
  await pause();
  await act(async () => asks.at(-1)!.fail());
  expect(document.querySelector(".error")).not.toBeNull();
  expect(seen()).not.toContain("нет такого");
});

test("всё найденное уже выбрано: сказано, почему список пуст", async () => {
  await type("мак", { taken: ["Мак голубой"] });
  await pause();
  await answer(["Мак голубой"]);
  expect(seen()).toBe(t.lookup.taken);
  await type("маки", { taken: ["Мак голубой"] });
  expect(seen()).toBe(t.lookup.busy);
  expect(document.querySelector(".search-late")).toBeNull();
});

test("прошлые строки стоят, пока идёт новый ответ, и уходят с пустым полем", async () => {
  await type("мак");
  await pause();
  await answer(["Мак голубой"]);
  expect(document.querySelector(".search-late")).toBeNull();
  await type("маки");
  expect(seen()).toBe("Мак голубой");
  // Они бледные и не нажимаются: это ответ на прошлый текст.
  expect(document.querySelector(".search-late")).not.toBeNull();
  await type("");
  expect(seen()).toBe("");
  await type("рис");
  expect(seen()).toBe(t.lookup.busy);
});

test("тот же текст после очистки ищется снова, а не висит в «Поиск…»", async () => {
  await type("мак");
  await pause();
  await answer(["Мак голубой"]);
  await type("");
  await pause(100);
  await type("мак");
  await pause();
  expect(asks).toHaveLength(2);
  await answer(["Мак голубой"]);
  expect(seen()).toBe("Мак голубой");
});

test("ответ старого запроса не показывается, смена условий ищет заново", async () => {
  await type("мак");
  await pause();
  const old = asks[0];
  await type("рис");
  await pause();
  await act(async () => old.answer(["Мак голубой"]));
  expect(seen()).toBe(t.lookup.busy);
  await answer(["Рис"]);
  await type("рис", { only: "+опт" });
  expect(asks.at(-1)!.q).toBe("рис+опт");
  await answer(["Рис оптом"]);
  expect(seen()).toBe("Рис оптом");
});

test("обрыв связи: «Повторить» ищет тот же текст ещё раз", async () => {
  await type("мак");
  await pause();
  await act(async () => asks.at(-1)!.fail());
  const button = document.querySelector<HTMLButtonElement>("p.error button")!;
  expect(button.textContent).toBe(t.retry);
  await act(async () => button.click());
  expect(asks.map((ask) => ask.q)).toEqual(["мак", "мак"]);
  expect(seen()).toBe(t.lookup.busy);
  await answer(["мак"]);
  expect(seen()).toBe("мак");
});
