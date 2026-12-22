import { expect, test } from "vitest";
import { splitActions } from "./actions";

const five = ["a", "b", "c", "d", "e"];

test("телефон: рядом с главным действием только меню", () => {
  expect(splitActions(five, "phone", true)).toEqual({ shown: [], hidden: five });
});

test("телефон без главного: 1 действие на виду", () => {
  expect(splitActions(five, "phone", false)).toEqual({
    shown: ["a"],
    hidden: ["b", "c", "d", "e"],
  });
});

test("меню ради 1 пункта не ставится", () => {
  expect(splitActions(["a"], "phone", true)).toEqual({ shown: ["a"], hidden: [] });
  expect(splitActions(five.slice(0, 4), "wide", true)).toEqual({
    shown: five.slice(0, 4),
    hidden: [],
  });
});

test("компьютер: 3 действия на виду, остальные в меню: ряд окна не переносится", () => {
  expect(splitActions(five, "wide", true)).toEqual({ shown: ["a", "b", "c"], hidden: ["d", "e"] });
});

test("узкое окно: 2 действия на виду, «Отменить заказ» не висит строкой ниже", () => {
  const four = five.slice(0, 4);
  expect(splitActions(four, "narrow", true)).toEqual({ shown: ["a", "b"], hidden: ["c", "d"] });
  expect(splitActions(five.slice(0, 3), "narrow", true).hidden).toEqual([]);
});
