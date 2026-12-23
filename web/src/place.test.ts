// Место в адресе и «Назад» (D-201): окно закрывается раньше, чем человек уходит из раздела.
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type * as PlaceModule from "./place";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let m: typeof PlaceModule;
let stop: (() => void) | null = null;
// Место, которое «показывает экран»: каркас отвечает, изменилось ли оно.
let screen = "";
const visits: string[] = [];

// jsdom меняет адрес и шлёт popstate не сразу: ждём конца шага и шагов, которые он вызвал.
const settle = () => new Promise((done) => setTimeout(done, 60));
async function back() {
  window.history.back();
  await settle();
}
function go(section: string, view = "", moved = true) {
  m.writePlace({ section, view }, moved);
  screen = window.location.hash;
}

beforeEach(async () => {
  vi.resetModules();
  // Каждый тест начинает с новой записи: прошлые тесты остаются под ней.
  window.history.pushState(null, "", "/#/before");
  window.history.pushState(null, "", "/");
  m = await import("./place");
  screen = "";
  visits.length = 0;
  stop = m.watchBack((place) => {
    const next = place ? m.placeHash(place) : "";
    if (next === screen) return false;
    screen = next;
    visits.push(next);
    return true;
  });
  go("my_day", "all", false);
});
afterEach(() => {
  stop?.();
  document.body.innerHTML = "";
});

describe("адрес", () => {
  test("место читается из адреса и пишется обратно", () => {
    expect(m.readPlace("#/clients/risk")).toEqual({ section: "clients", view: "risk" });
    expect(m.readPlace("#/chat")).toEqual({ section: "chat", view: "" });
    expect(m.placeHash({ section: "stock", view: "samples_issued" })).toBe(
      "#/stock/samples_issued",
    );
    for (const wrong of ["", "#", "#/", "#clients", "#/clients/risk/7", "#/Клиенты", "#/a b"])
      expect(m.readPlace(wrong)).toBeNull();
  });

  test("переход человека — новая запись, уточнение раздела — та же", () => {
    const before = window.history.length;
    go("claims");
    go("claims", "decision", false);
    expect(window.location.hash).toBe("#/claims/decision");
    expect(window.history.length).toBe(before + 1);
  });

  test("выход убирает место из адреса", () => {
    m.forgetPlace();
    expect(window.location.hash).toBe("");
  });
});

describe("«Назад»", () => {
  test("возвращает прошлое место", async () => {
    go("clients", "list");
    go("clients", "risk");
    await back();
    expect(visits).toEqual(["#/clients/list"]);
    await back();
    expect(visits).toEqual(["#/clients/list", "#/my_day/all"]);
  });

  test("закрывает верхнее окно, место остаётся", async () => {
    go("orders", "list");
    const first = vi.fn();
    const second = vi.fn();
    m.openLayer(first);
    m.openLayer(second);
    await back();
    expect([first.mock.calls.length, second.mock.calls.length]).toEqual([0, 1]);
    await back();
    expect([first.mock.calls.length, second.mock.calls.length]).toEqual([1, 1]);
    expect(visits).toEqual([]);
    await back();
    expect(visits).toEqual(["#/my_day/all"]);
  });

  test("окно, закрытое крестиком, лишнего шага не требует", async () => {
    go("orders", "list");
    for (let i = 0; i < 5; i += 1) m.openLayer(() => undefined)();
    await back();
    expect(visits).toEqual(["#/my_day/all"]);
  });

  test("окно уже закрыто, но ещё не снято с экрана: шаг идёт дальше", async () => {
    go("orders", "list");
    m.openLayer(() => false);
    await back();
    expect(visits).toEqual(["#/my_day/all"]);
  });

  test("новое место занимает запись закрытого окна", async () => {
    go("clients", "list");
    const close = m.openLayer(() => undefined);
    const before = window.history.length;
    close();
    go("chat");
    expect(window.history.length).toBe(before);
    await back();
    expect(visits).toEqual(["#/clients/list"]);
  });

  test("раздел сменил представление под окном: «Назад» закрывает только окно", async () => {
    go("claims", "decision");
    m.openLayer(() => undefined);
    go("claims", "work", false);
    await back();
    expect(visits).toEqual([]);
    expect(window.location.hash).toBe("#/claims/work");
  });

  test("«Вперёд» закрытое окно не открывает и с места не уводит", async () => {
    go("orders", "list");
    const close = vi.fn();
    m.openLayer(close);
    await back();
    window.history.forward();
    await settle();
    expect(close).toHaveBeenCalledTimes(1);
    expect(visits).toEqual([]);
    await back();
    expect(visits).toEqual(["#/my_day/all"]);
  });
});

// Что человек видел на месте (D-252): «Назад» возвращает к той же строке.
describe("память места", () => {
  // Экран ставит свои отборы, человек уходит с прокруткой top.
  const leave = async (values: Record<string, unknown>, top: number) => {
    const root = createRoot(document.createElement("div"));
    function Filters() {
      for (const [name, value] of Object.entries(values)) m.useSeen(name, value);
      return null;
    }
    await act(async () => root.render(createElement(Filters)));
    m.leavePlace(top);
    await act(async () => root.unmount());
  };
  const seen = () => [m.seenTop(), m.seenValue("clients.text", "")];

  test("«Назад» возвращает отбор и прокрутку, новое место начинается с начала", async () => {
    go("clients", "list");
    await leave({ "clients.text": "кафе" }, 500);
    go("chat");
    expect(seen()).toEqual([0, ""]);
    await back();
    expect(seen()).toEqual([500, "кафе"]);
    // Место того же номера, но другое: чужого отбора у него нет.
    go("chat");
    await leave({ "clients.text": "чат" }, 70);
    await back();
    go("orders");
    expect(seen()).toEqual([0, ""]);
  });

  test("человек ушёл из окна поверх списка: список помнит своё", async () => {
    go("clients", "list");
    m.openLayer(() => undefined);
    await leave({ "clients.text": "кафе" }, 500);
    go("chat");
    await back();
    expect(window.location.hash).toBe("#/clients/list");
    expect(seen()).toEqual([500, "кафе"]);
  });

  test("окно закрыли крестиком, потом ушли: новое место заняло его запись, список помнит своё", async () => {
    go("clients", "list");
    m.openLayer(() => undefined)();
    await leave({ "clients.text": "кафе" }, 500);
    go("chat");
    await back();
    expect(seen()).toEqual([500, "кафе"]);
  });

  test("отбор, снятый с экрана, следующему месту не достаётся", async () => {
    go("clients", "list");
    await leave({ "clients.text": "кафе" }, 500);
    go("orders", "list");
    await leave({}, 10);
    go("chat");
    await back();
    expect(seen()).toEqual([10, ""]);
  });

  test("выход стирает память: следующий человек чужих слов поиска не увидит", async () => {
    go("clients", "list");
    await leave({ "clients.text": "кафе" }, 500);
    m.forgetPlace();
    expect(seen()).toEqual([0, ""]);
  });

  test("адрес набрали руками: это новое место, прошлое помнит своё", async () => {
    await leave({ "clients.text": "первый экран" }, 30);
    go("clients", "list");
    const close = vi.fn();
    m.openLayer(close);
    await leave({ "clients.text": "кафе" }, 500);
    window.location.hash = "#/claims/work";
    await settle();
    expect(close).toHaveBeenCalledTimes(1);
    expect(visits).toEqual(["#/claims/work"]);
    expect(seen()).toEqual([0, ""]);
    await back();
    expect(visits).toEqual(["#/claims/work", "#/clients/list"]);
    expect(seen()).toEqual([500, "кафе"]);
  });
});

describe("прокрутка прошлого места", () => {
  // Экран, который пускает прокрутку не дальше своего роста.
  const grown = (most: number) => {
    const box = document.createElement("div");
    let top = 0;
    const state = { most };
    Object.defineProperty(box, "scrollTop", {
      get: () => top,
      set: (next: number) => {
        top = Math.min(next, state.most);
      },
    });
    return { box, state };
  };

  test("список дорос — экран встаёт на прошлую строку и больше не двигается", async () => {
    const { box, state } = grown(100);
    m.scrollBack([null, box], 500);
    expect(box.scrollTop).toBe(100);
    state.most = 900;
    await settle();
    expect(box.scrollTop).toBe(500);
    box.scrollTop = 40;
    await settle();
    expect(box.scrollTop).toBe(40);
  });

  test("человек взялся за экран: прокрутка его", async () => {
    const { box, state } = grown(100);
    m.scrollBack([box], 500);
    window.dispatchEvent(new Event("touchstart"));
    box.scrollTop = 60;
    state.most = 900;
    await settle();
    expect(box.scrollTop).toBe(60);
  });

  test("новое место показано с начала", () => {
    const { box } = grown(900);
    box.scrollTop = 300;
    m.scrollBack([box], 0);
    expect(box.scrollTop).toBe(0);
  });
});

test("useLayer: окно открыто — «Назад» закрывает его, снято с экрана — запись свободна", async () => {
  const closed = vi.fn();
  function Window({ on }: { on: boolean }) {
    m.useLayer(on, closed);
    return null;
  }
  const box = document.createElement("div");
  const root = createRoot(box);
  go("orders", "list");
  await act(async () => root.render(createElement(Window, { on: true })));
  await act(back);
  expect(closed).toHaveBeenCalledTimes(1);
  await act(async () => root.render(createElement(Window, { on: false })));
  await act(async () => root.render(createElement(Window, { on: true })));
  await act(async () => root.unmount());
  await back();
  expect(closed).toHaveBeenCalledTimes(1);
  expect(visits).toEqual(["#/my_day/all"]);
});
