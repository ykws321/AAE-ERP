import { describe, expect, it, test } from "vitest";
import {
  checkText,
  addLine,
  baseQuantity,
  checkLevel,
  draftFrom,
  emptyOrders,
  isManual,
  isShort,
  lineAmount,
  lineBody,
  fileTitle,
  mainAction,
  onecSaleText,
  orderSum,
  replaceLine,
  seesSums,
  stepState,
  stepsOf,
  stockText,
  stepAmount,
  nextFileKind,
  payDraft,
  payLate,
  payLeft,
  payParts,
  stageHint,
} from "./orders";
import { today } from "./format";
import { t } from "./strings";
import type { DraftLine } from "./orders";
import type { OnecSale, Order, OrderProduct } from "./types";

const NBSP = "\u00a0";
const plain = (text: string) => text.replaceAll(NBSP, " ");

function line(extra: Partial<DraftLine> = {}): DraftLine {
  return {
    product_id: 1,
    code: "P-1",
    name: "Глазурь (13кг)",
    unit: "кг",
    pack_base: "13.000",
    pack_label: "13 кг",
    mode: "packs",
    amount: "4",
    price: "",
    list_price: "1000.00",
    ...extra,
  };
}

const product: OrderProduct = {
  id: 2,
  code: "P-2",
  name: "Соль",
  unit: "кг",
  group: "",
  pack_base: null,
  pack_label: "",
  price: "100.50",
  price_date: null,
  stock: null,
  free: null,
  free_shelf: null,
  free_docs: null,
};

describe("ввод количества и цены", () => {
  it("«+» и «−» считают точно и понимают пробел в «1 000»", () => {
    // Было: «1 000» и «+» → 1; «1,3» и «−» → 0,30000000000000004.
    expect(stepAmount(`1${NBSP}000`, 1)).toBe("1001");
    expect(stepAmount("1 000", -1)).toBe("999");
    expect(stepAmount("1,3", -1)).toBe("0,3");
    expect(stepAmount("0,5", 1)).toBe("1,5");
    expect(stepAmount("1", -1)).toBe("1"); // до нуля не опускается
    expect(stepAmount("0,5", -1)).toBe("0,5");
    expect(stepAmount("", 1)).toBe("1");
  });

  it("переводит упаковки в базовую единицу", () => {
    expect(baseQuantity(line())).toBe("52.000");
    expect(baseQuantity(line({ amount: "1,5", pack_base: "0.500" }))).toBe("0.750");
    expect(baseQuantity(line({ mode: "quantity", amount: "2,5" }))).toBe("2.500");
    expect(baseQuantity(line({ amount: "" }))).toBeNull();
    expect(baseQuantity(line({ amount: "0" }))).toBeNull();
    expect(baseQuantity(line({ amount: "1.0005" }))).toBeNull();
    expect(baseQuantity(line({ amount: "-1" }))).toBeNull();
    expect(baseQuantity(line({ pack_base: null }))).toBeNull();
  });

  it("считает сумму до копеек, половина вверх", () => {
    expect(lineAmount(line())).toBe("52000.00");
    expect(lineAmount(line({ mode: "quantity", amount: "2.5", list_price: "100.50" }))).toBe(
      "251.25",
    );
    // 0,333 × 1,50 = 0,4995 → 0,50
    expect(lineAmount(line({ mode: "quantity", amount: "0.333", list_price: "1.50" }))).toBe(
      "0.50",
    );
    expect(lineAmount(line({ price: "950" }))).toBe("49400.00");
    expect(lineAmount(line({ list_price: null }))).toBeNull();
    expect(lineAmount(line({ price: "0,999" }))).toBeNull();
    // У цены 2 знака после запятой: 3 цифры — это разряды (T62, круг 110).
    expect(lineAmount(line({ price: "9,999" }))).toBe("519948.00");
    expect(lineAmount(line({ price: "12.500 тг" }))).toBe("650000.00");
    expect(orderSum([line(), line({ mode: "quantity", amount: "1", list_price: null })])).toBe(
      "52000.00",
    );
  });

  it("отмечает ручную цену как сервер", () => {
    expect(isManual(line())).toBe(false);
    expect(isManual(line({ price: "1000" }))).toBe(false);
    expect(isManual(line({ price: "999,99" }))).toBe(true);
    expect(isManual(line({ price: "5", list_price: null }))).toBe(true);
  });

  it("собирает строку для сервера", () => {
    expect(lineBody(line({ price: "12.500" })).price).toBe("12500");
    expect(lineBody(line({ mode: "quantity", amount: "1.500" })).quantity).toBe("1.500");
    expect(lineBody(line({ price: "950,5" }))).toEqual({
      product_id: 1,
      unit: "кг",
      packs: "4",
      quantity: "52.000",
      price: "950.5",
    });
    expect(lineBody(line({ mode: "quantity", amount: "" }))).toEqual({
      product_id: 1,
      unit: "кг",
      quantity: "0",
    });
  });
});

describe("строки заказа", () => {
  it("берёт строки сервера: цена в поле — только ручная", () => {
    const order = {
      lines_items: [
        {
          product_id: 1,
          code: "P-1",
          name: "Глазурь",
          unit: "кг",
          pack_base: "13.000",
          pack_label: "13 кг",
          packs: "4.000",
          quantity: "52.000",
          list_price: "1000.00",
          price: "1000.00",
          manual: false,
        },
        {
          product_id: 2,
          code: "P-2",
          name: "Соль",
          unit: "кг",
          pack_base: null,
          pack_label: "",
          packs: null,
          quantity: "1250.500",
          list_price: null,
          price: "90.00",
          manual: true,
        },
      ],
    } as unknown as Order;
    const [glaze, salt] = draftFrom(order);
    expect([glaze.mode, glaze.amount, glaze.price]).toEqual(["packs", "4", ""]);
    expect([salt.mode, salt.amount, salt.price]).toEqual(["quantity", "1250,5", "90"]);
  });

  it("второе нажатие на товар добавляет 1 к количеству", () => {
    const once = addLine([], product);
    expect(once).toHaveLength(1);
    expect([once[0].mode, once[0].amount, once[0].list_price]).toEqual(["quantity", "1", "100.50"]);
    const twice = addLine(once, product);
    expect(twice).toHaveLength(1);
    expect(twice[0].amount).toBe("2");
    const packed = addLine([], { ...product, id: 3, pack_base: "25.000" });
    expect(packed[0].mode).toBe("packs");
  });
});

describe("этапы заказа", () => {
  it("ставит оплату до или после отгрузки по условиям", () => {
    expect(stepsOf({ deferral_days: 0 }).slice(4)).toEqual(["payment", "shipment", "closed"]);
    expect(stepsOf({ deferral_days: 7 }).slice(4)).toEqual(["shipment", "payment", "closed"]);
  });

  it("отмечает пройденный, текущий и следующий шаг", () => {
    const steps = stepsOf({ deferral_days: 0 });
    expect(stepState(steps, "documents", "reserve")).toBe("done");
    expect(stepState(steps, "documents", "documents")).toBe("now");
    expect(stepState(steps, "documents", "payment")).toBe("next");
    expect(stepState(steps, "closed", "shipment")).toBe("done");
    expect(stepState(steps, "cancelled", "draft")).toBe("next");
  });

  it("называет итог проверки", () => {
    expect(checkLevel([{ level: "info" }])).toBe("ok");
    expect(checkLevel([{ level: "info" }, { level: "approval" }])).toBe("approval");
    expect(checkLevel([{ level: "approval" }, { level: "block" }])).toBe("block");
  });
});

describe("строка проверки заказа", () => {
  it("пишет долг, лимит и сумму просрочки как деньги", () => {
    const limit = {
      code: "credit_limit",
      level: "approval",
      debt: "0",
      limit: "500000.00",
    } as const;
    expect(checkText(limit)).toBe(
      "Долг с заказом выше кредитного лимита. Долг 0\u00a0₸, лимит 500\u00a0000\u00a0₸.",
    );
    const late = { code: "overdue", level: "approval", orders: 2, sum: "1250.5" } as const;
    expect(checkText(late)).toBe("У клиента просрочена оплата: заказов 2 на 1\u00a0250,50\u00a0₸.");
  });

  it("неизвестный код показывает сам код", () => {
    expect(checkText({ code: "new_rule", level: "info" })).toBe("new_rule");
  });
});

describe("остаток 1С под строкой заказа (S35)", () => {
  it("остаток и свободный остаток; свободно меньше нуля — 0; нет среза — ничего", () => {
    expect(stockText({ stock: "60.000", free: "8.000" }, "кг")).toBe(
      "Остаток 1С: 60\u00a0кг, свободно\u00a08\u00a0кг",
    );
    expect(stockText({ stock: "1250.500", free: "-3.000" }, "кг")).toBe(
      "Остаток 1С: 1\u00a0250,5\u00a0кг, свободно\u00a00\u00a0кг",
    );
    // Товар без единицы: без лишнего пробела.
    expect(stockText({ stock: "6.000", free: "4.000" }, "")).toBe("Остаток 1С: 6, свободно\u00a04");
    expect(stockText({ stock: null, free: null }, "кг")).toBeNull();
    // 2 базы 1С (S69): оба числа, меньше нуля — 0; 1 база (null) — прежняя строка.
    const both = { stock: "5.000", free: "2.000", free_shelf: "9.000", free_docs: "-1.000" };
    expect(stockText(both, "кг")).toBe(
      "На складе 9\u00a0кг\u00a0· с\u00a0документами\u00a00\u00a0кг",
    );
    const one = { stock: "6.000", free: "4.000", free_shelf: null, free_docs: null };
    expect(stockText(one, "")).toBe("Остаток 1С: 6, свободно\u00a04");
    expect(stockText(undefined, "кг")).toBeNull();
  });
});

describe("замены и нехватка (S35)", () => {
  it("видит нехватку по свободному остатку", () => {
    expect(isShort({ free: "5.000", quantity: "52.000" })).toBe(true);
    expect(isShort({ free: "52.000", quantity: "52.000" })).toBe(false);
    expect(isShort({ free: "-3.000", quantity: "1.000" })).toBe(true);
    expect(isShort({ free: null, quantity: "1.000" })).toBe(false);
    expect(isShort(undefined)).toBe(false);
  });

  it("меняет товар строки и сохраняет количество в единицах", () => {
    const [swapped] = replaceLine([line()], 0, product, "52.000");
    expect([swapped.product_id, swapped.mode, swapped.amount]).toEqual([2, "quantity", "52"]);
    expect(swapped.list_price).toBe("100.50");
  });

  it("замену в другой единице не считает: 100 кг не равно 100 шт (круг 86)", () => {
    const piece = { ...product, unit: "шт", pack_base: null };
    const [swapped] = replaceLine([line()], 0, piece, "52.000");
    expect([swapped.product_id, swapped.unit, swapped.amount]).toEqual([2, "шт", ""]);
    expect(swapped.was).toEqual({ quantity: "52.000", unit: "кг", saved: false });
    // Пустое число сервер не примет: 52 шт сами не появятся.
    expect(lineBody(swapped).quantity).toBe("0");
    const known = line({ product_id: 2, unit: "шт", mode: "quantity", amount: "3" });
    const rows = replaceLine([line(), known, line({ product_id: 7 })], 0, piece, "52.000");
    expect(rows.map((row) => [row.product_id, row.amount, row.was?.quantity])).toEqual([
      [2, "3", "52.000"],
      [7, line().amount, undefined],
    ]);
    // «Кг.» и «кг» — 1 единица.
    expect(replaceLine([line()], 0, { ...product, unit: "Кг." }, "52.000")[0].amount).toBe("52");
  });

  it("складывает количество, когда замена уже есть в заказе", () => {
    const known = line({ product_id: 2, mode: "quantity", amount: "3", pack_base: null });
    const rows = replaceLine([line(), known], 0, product, "52.000");
    expect(rows.map((row) => [row.product_id, row.amount])).toEqual([[2, "55"]]);
  });
});

describe("накладная в 1С (S10)", () => {
  const sale = (extra: Partial<OnecSale>): OnecSale => ({
    base: "main",
    status: "queued",
    number: "",
    posted: false,
    error: "",
    error_text: "",
    created_at: "2026-12-04T10:00:00Z",
    done_at: null,
    ...extra,
  });

  it("называет состояние задания", () => {
    expect(onecSaleText(sale({}))).toContain("ждёт обмена");
    expect(onecSaleText(sale({ status: "taken" }))).toContain("создаёт");
    expect(onecSaleText(sale({ status: "done", number: "00000004762" }))).toBe(
      "Накладная в\u00a01С №\u00a04762: создана, ждёт проведения бухгалтерией",
    );
  });

  it("различает проведённую накладную и отказ 1С в проведении (A-022)", () => {
    expect(onecSaleText(sale({ status: "done", number: "7", posted: true }))).toBe(
      "Накладная в\u00a01С №\u00a07: создана и проведена",
    );
    expect(onecSaleText(sale({ status: "done", number: "7", error_text: "Нет товара" }))).toBe(
      "Накладная в\u00a01С №\u00a07: создана, 1С не провела: Нет товара",
    );
  });

  it("переводит код отказа в причину, незнакомый код — в общую", () => {
    expect(onecSaleText(sale({ status: "failed", error: "no_contract" }))).toBe(
      "Накладная в\u00a01С не создана: у клиента в 1С нет договора, образца договора нет",
    );
    expect(onecSaleText(sale({ status: "failed", error: "new_code" }))).toBe(
      "Накладная в\u00a01С не создана: 1С отказала",
    );
  });

  it("называет вторую базу 1С (T43)", () => {
    expect(onecSaleText(sale({ base: "second", status: "done", number: "71" }))).toBe(
      "Накладная во второй базе\u00a01С №\u00a071: создана, ждёт проведения бухгалтерией",
    );
    expect(onecSaleText(sale({ base: "second" }))).toBe(
      "Накладная во второй базе\u00a01С: ждёт обмена с 1С, до 5\u00a0минут",
    );
  });
});

test("главное действие заказа — шаг этапа, а не первое попавшееся", () => {
  const all = ["upload", "onec_sale", "handed", "pay", "pack", "ship", "cancel"];
  expect(mainAction("draft", ["submit", "cancel"])).toBe("submit");
  expect(mainAction("check", ["approve", "draft"])).toBe("approve");
  expect(mainAction("reserve", all)).toBe("upload");
  expect(mainAction("documents", all)).toBe("handed");
  expect(mainAction("payment", all)).toBe("pay");
  // Метка «Соберите заказ» и главная кнопка зовут к 1 делу. Собран — остаётся «Отгружено».
  expect(mainAction("shipment", all)).toBe("pack");
  expect(mainAction("shipment", ["ship", "unpack", "pay", "picking"])).toBe("ship");
});

test("заказ с отсрочкой: до отгрузки «Оплата получена» главной не бывает", () => {
  const accountant = ["upload", "onec_sale", "pay", "picking"];
  expect(mainAction("documents", accountant)).toBe("pay"); // предоплата: деньги ждут сейчас
  expect(mainAction("documents", accountant, true)).toBe(null);
  expect(mainAction("documents", ["pay", "pack"], true)).toBe("pack");
  expect(mainAction("payment", accountant, true)).toBe("pay");
});

test("срок оплаты стоит под лентой шагов", () => {
  const at = (stage: string, due_on: string | null) => stageHint({ stage, due_on } as Order);
  expect(at("payment", "2126-01-07")).toBe(t.orders.payTill("07.01.2126"));
  expect(at("payment", "2026-01-07")).toBe(t.orders.payLate("07.01.2026"));
  expect(at("payment", null)).toBe(t.orderStageHints.payment);
  expect(at("closed", "2026-01-07")).toBe(t.orderStageHints.closed);
  expect(payLate({ stage: "closed", due_on: "2026-01-07" })).toBe(false);
  expect(payLate({ stage: "payment", due_on: today() })).toBe(false); // платят до конца дня
});

test("клиент должен не всю сумму: окно, список и напоминание называют остаток (T78)", () => {
  const order = {
    ...{ id: 5, stage: "payment", due_on: "2026-01-07" },
    ...{ total: "62000.00", paid_sum: "42000.00", left_sum: "20000.00" },
  } as Order;
  const parts = (extra: Partial<Order> = {}) => plain(payParts({ ...order, ...extra }));
  expect(parts()).toBe("Оплачено 42 000 ₸, осталось 20 000 ₸.");
  expect(stageHint(order)).toBe(t.orders.payLate("07.01.2026"));
  expect(plain(payDraft(order))).toContain("заказа № 5 на остаток 20 000 ₸. Срок был 07.01.2026");
  const whole = { ...order, paid_sum: null, left_sum: null };
  expect(payParts(whole)).toBe("");
  expect(plain(payDraft(whole))).toContain("заказа № 5 на 62 000 ₸. Срок был 07.01.2026");
  // Клиент вернул часть товара: в 1С он должен меньше.
  expect(parts({ left_sum: "15000.00" })).toBe(
    "Оплачено 42 000 ₸, возврат или скидка в 1С 5 000 ₸, осталось 15 000 ₸.",
  );
  expect(parts({ paid_sum: "0.00", left_sum: "60000.00" })).toBe(
    "Возврат или скидка в 1С 2 000 ₸, осталось 60 000 ₸.",
  );
  // Вернул всё: долга нет, просрочки тоже.
  const nothing = { ...order, paid_sum: "0.00", left_sum: "0.00" };
  expect(payLate(nothing)).toBe(false);
  expect(plain(payParts(nothing))).toBe("Возврат или скидка в 1С 62 000 ₸, осталось 0 ₸.");
  expect(stageHint(nothing)).toBe(t.orders.payNothing);
  // Заказ закрыла CRM по возврату (D-317): «отгружен и оплачен» было бы неправдой.
  expect(stageHint({ ...nothing, stage: "closed" })).toBe(t.orders.closedBack);
  expect(stageHint({ ...whole, stage: "closed" })).toBe(t.orderStageHints.closed);
  expect([payLeft({}), payLeft({ left_sum: null })]).toEqual(["", ""]);
  expect([payLeft(order), payLeft(nothing)].map(plain)).toEqual(["20 000 ₸", "0 ₸"]);
});

test("первым кладут счёт, а у отсрочки и после счёта — накладную", () => {
  const kind = (deferral_days: number, kinds: string[]) =>
    nextFileKind({ deferral_days, files: kinds.map((item) => ({ kind: item })) } as Order);
  expect([kind(0, []), kind(0, ["order"]), kind(0, ["invoice"]), kind(14, [])]).toEqual([
    ...["invoice", "invoice", "waybill", "waybill"],
  ]);
});

test("нет права на шаг этапа: склад видит «Собран», чтение — без главного действия", () => {
  expect(mainAction("documents", ["pack", "picking"])).toBe("pack");
  expect(mainAction("closed", ["send", "repeat"])).toBe(null);
  // РОП документ не кладёт: его шаг на резерве — накладная в 1С.
  expect(mainAction("reserve", ["onec_sale", "extend", "cancel"])).toBe("onec_sale");
});

test("имя документа не повторяет его вид", () => {
  expect(fileTitle({ kind: "invoice", name: "Счёт 17.pdf" })).toBe("Счёт 17.pdf");
  expect(fileTitle({ kind: "invoice", name: "scan-17.pdf" })).toBe("Счёт: scan-17.pdf");
  // «Накладная: Расходная накладная 4774.pdf» называла вид дважды.
  const form = "Расходная накладная 4774.pdf";
  expect(fileTitle({ kind: "waybill", name: form })).toBe(form);
});

describe("пустой список заказов (T62)", () => {
  it("совет «Создайте заказ» видит только тот, кто создаёт заказы", () => {
    expect(emptyOrders(false, true)).toEqual({
      title: "Заказов нет.",
      hint: "Создайте заказ кнопкой «Новый заказ» или из карточки клиента.",
    });
    expect(emptyOrders(false, false).hint).toBeUndefined();
  });

  it("поиск без результата не советует создать заказ", () => {
    expect(emptyOrders(true, true)).toEqual({ title: "По этому запросу заказов нет." });
  });
});

test("колонка «Сумма» есть, если роль видит хотя бы 1 сумму", () => {
  expect(seesSums([{ total: null }, { total: "0.00" }])).toBe(true);
  expect(seesSums([{ total: null }, { total: null }])).toBe(false);
});

test("строка журнала заказа: правки подряд — числом, сумма — после последней", () => {
  const edited = t.orderEvents["orders.changed"];
  expect(t.orders.event(edited, 14, "62 000 ₸")).toBe(
    `Изменён\u00a0· правок:${NBSP}14\u00a0· сумма 62 000 ₸`,
  );
  // 1 правка без суммы и любое другое действие — только имя.
  expect(t.orders.event(edited, 1, "")).toBe("Изменён");
});
