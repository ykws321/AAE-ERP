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
  screen = m.placeHash({ section, view });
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

  test("запись в адресе — вид и номер, без имени и телефона (T73)", () => {
    const order = { kind: "order", id: 325 } as const;
    const place = { section: "orders", view: "list", card: order };
    expect(m.readPlace("#/orders/list/order-325")).toEqual(place);
    expect(m.placeHash(place)).toBe("#/orders/list/order-325");
    expect(m.readPlace("#/clients/client-7")).toEqual({
      ...{ section: "clients", view: "", card: { kind: "client", id: 7 } },
    });
    // Ссылка ведёт в раздел записи: коллега открывает её не с того места, где стоял я.
    window.history.replaceState(null, "", "/?a=1#/my_day/all");
    const start = `${window.location.origin}/#/`;
    expect(m.cardLink(order)).toBe(`${start}orders/order-325`);
    expect(m.cardLink({ kind: "client", id: 7 })).toBe(`${start}clients/client-7`);
    expect(m.cardLink({ kind: "deal", id: 5 })).toBe(`${start}clients/deal-5`);
    expect(m.cardLink({ kind: "claim", id: 3 })).toBe(`${start}claims/claim-3`);
    const wrong = ["order-0", "order-07", "order-1234567890", "order-", "order-7/8", "user-7"];
    for (const card of wrong) expect(m.readPlace(`#/orders/list/${card}`)).toBeNull();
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

// Открытая запись стоит в адресе (T73, D-315): её ссылку отправляют коллеге.
describe("запись в адресе", () => {
  const order = { kind: "order", id: 325 } as const;
  const client = { kind: "client", id: 7 } as const;
  const hash = () => window.location.hash;
  // Каркас открывает запись, которую назвал адрес: окно встаёт поверх места.
  const opened: string[] = [];
  const shellOpens = () => {
    stop?.();
    stop = m.watchBack((place) => {
      const card = place?.card ? m.takeCard() : null;
      const next = place ? m.placeHash({ ...place, card: undefined }) : "";
      const other = next !== screen;
      screen = next;
      if (other) visits.push(next);
      if (card) {
        opened.push(`${card.kind}-${card.id}`);
        m.openLayer(() => undefined, card);
      }
      return other || card !== null;
    });
  };
  beforeEach(() => {
    opened.length = 0;
    shellOpens();
    go("orders", "list");
  });

  test("окно ставит номер в адрес, крестик и «Назад» убирают", async () => {
    const close = m.openLayer(() => undefined, order);
    expect(hash()).toBe("#/orders/list/order-325");
    close();
    expect(hash()).toBe("#/orders/list");
    m.openLayer(() => undefined, order);
    await back();
    expect([hash(), opened, visits]).toEqual(["#/orders/list", [], []]);
  });

  test("вопрос поверх заказа адрес не меняет, карточка клиента — меняет и возвращает", async () => {
    m.openLayer(() => undefined, order);
    const ask = m.openLayer(() => undefined);
    expect(hash()).toBe("#/orders/list/order-325");
    ask();
    const card = m.openLayer(() => undefined, client);
    expect(hash()).toBe("#/orders/list/client-7");
    card();
    expect(hash()).toBe("#/orders/list/order-325");
    m.openLayer(() => undefined, client);
    await back();
    expect([hash(), opened]).toEqual(["#/orders/list/order-325", []]);
  });

  test("раздел уточнил представление под окном: запись остаётся в адресе", () => {
    m.openLayer(() => undefined, order);
    go("orders", "mine", false);
    expect(hash()).toBe("#/orders/mine/order-325");
  });

  test("«Вперёд» открывает запись снова, «Назад» её закрывает", async () => {
    m.openLayer(() => undefined, order);
    await back();
    window.history.forward();
    await settle();
    expect([hash(), opened]).toEqual(["#/orders/list/order-325", ["order-325"]]);
    await back();
    expect([hash(), opened.length, visits]).toEqual(["#/orders/list", 1, []]);
    await back();
    expect(visits).toEqual(["#/my_day/all"]);
  });

  test("меню окна заняло свою запись, окно закрыли крестиком: «Назад» его не открывает", async () => {
    const close = m.openLayer(() => undefined, order);
    m.openLayer(() => undefined)();
    close();
    expect(hash()).toBe("#/orders/list");
    await back();
    expect([opened, visits]).toEqual([[], ["#/my_day/all"]]);
  });

  test("из закрытого заказа ушли в другой раздел: «Назад» ведёт к списку без записи", async () => {
    const close = m.openLayer(() => undefined, order);
    m.openLayer(() => undefined)();
    close();
    go("claims", "work");
    await back();
    expect([hash(), opened, visits]).toEqual(["#/orders/list", [], ["#/orders/list"]]);
  });

  test("из открытой карточки ушли в другой раздел: «Назад» ведёт в неё, затем в заказ под ней", async () => {
    // Каркас снимает окна, когда показывает другой раздел.
    const windows = [m.openLayer(() => undefined, order), m.openLayer(() => undefined, client)];
    m.leavePlace(300, true);
    for (const close of windows) close();
    go("chat", "dialogs");
    expect(hash()).toBe("#/chat/dialogs");
    await back();
    expect([hash(), opened]).toEqual(["#/orders/list/client-7", ["client-7"]]);
    expect(m.seenTop()).toBe(300);
    await back();
    expect([hash(), opened]).toEqual(["#/orders/list/order-325", ["client-7", "order-325"]]);
    await back();
    expect([hash(), opened.length]).toEqual(["#/orders/list", 2]);
    await back();
    expect(hash()).toBe("#/my_day/all");
  });

  test("меню карточки закрылось само: новый раздел занимает его запись, карточка остаётся", async () => {
    const card = m.openLayer(() => undefined, client);
    const menu = m.openLayer(() => undefined);
    menu();
    m.leavePlace(0, true);
    card();
    go("chat", "dialogs");
    await back();
    expect([hash(), opened]).toEqual(["#/orders/list/client-7", ["client-7"]]);
    await back();
    expect([hash(), opened.length]).toEqual(["#/orders/list", 1]);
  });

  test("телефон: из карточки открыли диалог, «Назад» возвращает в карточку за 1 шаг", async () => {
    const card = m.openLayer(() => undefined, client);
    m.leavePlace(0, true);
    card();
    // Диалог на телефоне лежит поверх списка и встаёт раньше, чем каркас записал новое место.
    const closed = vi.fn();
    m.openLayer(closed);
    go("chat", "dialogs");
    expect(hash()).toBe("#/chat/dialogs");
    await back();
    expect([hash(), opened, closed.mock.calls.length]).toEqual([
      "#/orders/list/client-7",
      ["client-7"],
      1,
    ]);
    await back();
    expect([hash(), opened.length]).toEqual(["#/orders/list", 1]);
  });

  test("ушли из меню карточки: лишнего шага нет, «Назад» ведёт в карточку", async () => {
    const windows = [m.openLayer(() => undefined, client), m.openLayer(() => undefined)];
    const length = window.history.length;
    m.leavePlace(0, true);
    for (const close of windows) close();
    go("chat", "dialogs");
    expect(window.history.length).toBe(length);
    await back();
    expect([hash(), opened]).toEqual(["#/orders/list/client-7", ["client-7"]]);
  });

  test("под карточкой сменили представление раздела: карточка закрыта, в адресе её нет", async () => {
    const close = m.openLayer(() => undefined, client);
    m.leavePlace(0);
    close();
    expect(hash()).toBe("#/orders/list");
    go("orders", "waiting");
    await back();
    expect([hash(), opened]).toEqual(["#/orders/list", []]);
  });

  test("ушли из окна без адреса: «Назад» ведёт к списку, лишней записи нет", async () => {
    const close = m.openLayer(() => undefined);
    const length = window.history.length;
    m.leavePlace(0, true);
    close();
    go("chat", "dialogs");
    expect(window.history.length).toBe(length);
    await back();
    expect([hash(), opened]).toEqual(["#/orders/list", []]);
  });

  test("«Вперёд» к карточке поверх заказа: крестик заказа убирает его из адреса", async () => {
    const close = m.openLayer(() => undefined, order);
    m.openLayer(() => undefined, client);
    await back();
    window.history.forward();
    await settle();
    expect([hash(), opened]).toEqual(["#/orders/list/client-7", ["client-7"]]);
    await back();
    close();
    expect(hash()).toBe("#/orders/list");
  });

  test("«Назад» к карточке и «Вперёд» в раздел: карточка не теряется", async () => {
    const card = m.openLayer(() => undefined, client);
    m.leavePlace(0, true);
    card();
    go("chat", "dialogs");
    let shut = () => undefined as void;
    stop?.();
    // Каркас: показал другой раздел — снял окна.
    stop = m.watchBack((place) => {
      const next = place?.card ? m.takeCard() : null;
      const other = place?.section !== m.readPlace(screen)?.section;
      screen = place ? m.placeHash({ ...place, card: undefined }) : "";
      if (other) shut();
      shut = () => undefined;
      if (next) {
        opened.push(`${next.kind}-${next.id}`);
        shut = m.openLayer(() => undefined, next);
      }
      return other || next !== null;
    });
    for (let step = 1; step <= 2; step += 1) {
      await back();
      expect([hash(), opened.length]).toEqual(["#/orders/list/client-7", step]);
      window.history.forward();
      await settle();
      expect(hash()).toBe("#/chat/dialogs");
    }
  });

  test("после возврата крестик убирает карточку из адреса, следующее место занимает её запись", async () => {
    const card = m.openLayer(() => undefined, client);
    m.leavePlace(0, true);
    card();
    go("chat", "dialogs");
    let shut = () => undefined as void;
    stop?.();
    stop = m.watchBack((place) => {
      const next = place?.card ? m.takeCard() : null;
      screen = place ? m.placeHash({ ...place, card: undefined }) : "";
      if (next) shut = m.openLayer(() => undefined, next);
      return true;
    });
    await back();
    shut();
    expect(hash()).toBe("#/orders/list");
    const length = window.history.length;
    go("claims", "work");
    expect(window.history.length).toBe(length);
  });

  test("запись закрытого окна занял другой заказ: его «Вперёд» открывает", async () => {
    const close = m.openLayer(() => undefined, client);
    m.openLayer(() => undefined)();
    close();
    await back();
    go("orders", "list");
    m.openLayer(() => undefined, order);
    await back();
    window.history.forward();
    await settle();
    expect(opened).toEqual(["order-325"]);
  });

  test("ссылку вставили в открытую CRM: окна закрылись, запись открыта в своём разделе", async () => {
    const close = vi.fn();
    m.openLayer(close, order);
    window.location.hash = "#/clients/client-7";
    await settle();
    expect(close).toHaveBeenCalledTimes(1);
    expect([hash(), opened, visits]).toEqual(["#/clients/client-7", ["client-7"], ["#/clients"]]);
    await back();
    expect(hash()).toBe("#/clients");
  });

  test("та же ссылка ещё раз открывает запись, а не закрывает её", async () => {
    m.openLayer(() => undefined, order);
    window.location.hash = "#/orders/order-325";
    await settle();
    expect(opened).toEqual(["order-325"]);
  });

  test("обновление страницы: запись на месте, «Назад» закрывает её 1 раз", async () => {
    m.openLayer(() => undefined, order);
    m.openLayer(() => undefined); // вопрос: его запись помнит тот же заказ
    stop?.();
    vi.resetModules();
    m = await import("./place");
    shellOpens();
    expect(m.takeCard()).toEqual(order);
    expect(hash()).toBe("#/orders/list");
    const before = window.history.length;
    m.openLayer(() => undefined, order);
    go("orders", "list", false);
    expect([hash(), window.history.length]).toEqual(["#/orders/list/order-325", before]);
    await back();
    expect([hash(), opened]).toEqual(["#/orders/list", []]);
    await back();
    expect(visits).toEqual(["#/my_day/all"]);
  });

  test.each([client, { kind: "order", id: 326 } as const, { kind: "client", id: 325 } as const])(
    "обновление страницы на %o поверх заказа: «Назад» возвращает заказ",
    async (top) => {
      m.openLayer(() => undefined, order);
      m.openLayer(() => undefined, top);
      stop?.();
      vi.resetModules();
      m = await import("./place");
      shellOpens();
      expect(m.takeCard()).toEqual(top);
      m.openLayer(() => undefined, top);
      go("orders", "list", false);
      await back();
      expect([hash(), opened]).toEqual(["#/orders/list/order-325", ["order-325"]]);
      await back();
      expect([hash(), opened.length]).toEqual(["#/orders/list", 1]);
    },
  );

  test("обновили страницу, закрыли заказ крестиком: «Назад» его не открывает", async () => {
    m.openLayer(() => undefined, order);
    m.openLayer(() => undefined)(); // меню окна закрыто, его запись помнит тот же заказ
    stop?.();
    vi.resetModules();
    m = await import("./place");
    shellOpens();
    m.openLayer(() => undefined, m.takeCard()!)();
    expect(hash()).toBe("#/orders/list");
    await back();
    expect([opened, visits]).toEqual([[], ["#/my_day/all"]]);
  });

  test("одну запись закрыли, следующую открыли на её месте: «Вперёд» открывает следующую", async () => {
    m.openLayer(() => undefined, order)();
    m.openLayer(() => undefined, client);
    await back();
    window.history.forward();
    await settle();
    expect(opened).toEqual(["client-7"]);
  });

  test("ту же запись закрыли крестиком раньше: «Вперёд» всё равно её открывает", async () => {
    m.openLayer(() => undefined, order)();
    go("claims", "work");
    m.openLayer(() => undefined, order);
    await back();
    window.history.forward();
    await settle();
    expect(opened).toEqual(["order-325"]);
  });

  test("окно показало другую запись: адрес называет её", async () => {
    const root = createRoot(document.createElement("div"));
    const show = (id: number) => act(async () => root.render(createElement(Window, { id })));
    function Window({ id }: { id: number }) {
      m.useLayer(true, () => undefined, 0, { kind: "order", id });
      return null;
    }
    await show(1);
    expect(hash()).toBe("#/orders/list/order-1");
    await show(2);
    expect(hash()).toBe("#/orders/list/order-2");
    await act(async () => root.unmount());
    expect(hash()).toBe("#/orders/list");
  });

  test("ту же запись открыли снова после крестика: «Вперёд» её открывает", async () => {
    m.openLayer(() => undefined, order)();
    m.openLayer(() => undefined, order);
    await back();
    window.history.forward();
    await settle();
    expect(opened).toEqual(["order-325"]);
  });

  describe("пока экран заблокирован, нажали «Вперёд»", () => {
    beforeEach(async () => {
      go("claims", "work");
      await back();
      stop?.();
      window.history.forward();
      await settle();
      expect(hash()).toBe("#/claims/work");
      shellOpens();
      screen = "#/claims/work";
    });

    test("после входа «Назад» закрывает окно", async () => {
      const close = vi.fn();
      m.openLayer(close, client);
      await back();
      expect([hash(), close.mock.calls.length]).toEqual(["#/claims/work", 1]);
    });

    test("после входа место помнит прокрутку", async () => {
      m.leavePlace(70);
      go("chat");
      await back();
      expect([hash(), m.seenTop()]).toEqual(["#/claims/work", 70]);
    });
  });

  test("экран заблокирован: адрес помнит запись, вход её вернёт", () => {
    const close = m.openLayer(() => undefined, order);
    stop?.();
    close();
    expect(hash()).toBe("#/orders/list/order-325");
    expect(m.takeCard()).toEqual(order);
    expect(m.takeCard()).toBeNull();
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

  test("список просят открыть с текстом: остальные отборы — как в новом списке", async () => {
    go("clients", "list");
    await leave({ "clients.text": "кафе", "clients.city": "Астана" }, 0);
    m.askList({ "clients.text": "проба" });
    // Прошлый город спрятал бы найденное.
    expect(m.seenValue("clients.text", "")).toBe("проба");
    expect(m.seenValue("clients.city", "")).toBe("");
    m.forgetSeen();
    expect(m.seenValue("clients.text", "")).toBe("");
  });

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
