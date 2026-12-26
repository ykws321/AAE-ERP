// Заказ (S09, D-072): ввод менеджера в строки для сервера и сумма строки до ответа сервера.
// Сервер считает сумму сам. Расчёт здесь только показывает число сразу при вводе.
import { getJson } from "./api";
import { now } from "./clock";
import {
  cleanMoney,
  cleanNumber,
  formatDate,
  formatMoment,
  formatMoney,
  formatQty,
  plainNumber,
  today,
} from "./format";
import { t } from "./strings";
import type {
  ClientOrders,
  OnecSale,
  Order,
  OrderCheck,
  OrderEvent,
  OrderFile,
  OrderLine,
  OrderProduct,
  OrderRow,
  OrdersSetup,
  Supply,
} from "./types";

let setupCache: Promise<OrdersSetup> | null = null;

// Настройки раздела: типы цен и права. Запрос идёт 1 раз за сеанс страницы.
export function loadOrdersSetup(): Promise<OrdersSetup> {
  if (!setupCache) {
    setupCache = getJson<OrdersSetup>("/api/v1/orders/setup").catch((problem: unknown) => {
      setupCache = null;
      throw problem;
    });
  }
  return setupCache;
}

// После смены настройки заказов (S65, D-148) права экрана читаются заново.
export function resetOrdersSetup(): void {
  setupCache = null;
}

// Сумма в тенге. Складу цены не приходят: прочерк.
export function money(value: string | null): string {
  return value === null ? "—" : `${formatMoney(value)}\u00a0₸`;
}

// Этапы воронки 2 по порядку. Порядок оплаты и отгрузки зависит от условий оплаты.
export const OPEN_STAGES = ["draft", "check", "reserve", "documents", "payment", "shipment"];

export type DraftLine = {
  product_id: number;
  code: string;
  name: string;
  unit: string;
  pack_base: string | null;
  pack_label: string;
  // Ввод количества: в упаковках или в базовой единице.
  mode: "packs" | "quantity";
  amount: string;
  // Ввод цены. Пусто — цена прайса.
  price: string;
  list_price: string | null;
  // Количество введено в другой единице: 1С сменила её или товар заменили. Экран говорит, сколько
  // было. saved — так строка стоит на сервере, и пока человек не ввёл число, она такой и остаётся.
  was?: { quantity: string; unit: string; saved: boolean };
};

// Десятичная строка как целое число с places знаками после точки. Плохой ввод — null.
function scaled(text: string, places: number): bigint | null {
  const match = /^(\d+)(?:\.(\d*))?$/.exec(cleanNumber(text));
  if (!match) return null;
  const part = match[2] ?? "";
  if (part.length > places) return null;
  return BigInt(match[1] + part.padEnd(places, "0"));
}

function unscaled(value: bigint, places: number): string {
  const text = value.toString().padStart(places + 1, "0");
  return `${text.slice(0, -places)}.${text.slice(-places)}`;
}

// Округление до половины вверх при делении на 10^digits.
function rounded(value: bigint, digits: number): bigint {
  const unit = 10n ** BigInt(digits);
  return (value + unit / 2n) / unit;
}

// Количество строки в базовой единице: упаковки × размер упаковки.
export function baseQuantity(line: DraftLine): string | null {
  const amount = scaled(line.amount, 3);
  if (amount === null || amount === 0n) return null;
  if (line.mode === "quantity") return unscaled(amount, 3);
  const pack = line.pack_base ? scaled(line.pack_base, 3) : null;
  if (pack === null) return null;
  return unscaled(rounded(amount * pack, 3), 3);
}

// Цена строки: ввод человека или цена прайса.
export function linePrice(line: DraftLine): string | null {
  const typed = cleanMoney(line.price);
  if (line.price.trim()) return scaled(typed, 2) === null ? null : typed;
  return line.list_price;
}

// Сумма строки: количество × цена, до копеек, половина вверх. Нет числа — null.
export function lineAmount(line: DraftLine): string | null {
  const quantity = baseQuantity(line);
  const price = linePrice(line);
  if (quantity === null || price === null) return null;
  const value = (scaled(quantity, 3) ?? 0n) * (scaled(price, 2) ?? 0n);
  return unscaled(rounded(value, 3), 2);
}

export function orderSum(lines: DraftLine[]): string {
  let total = 0n;
  for (const line of lines) total += scaled(lineAmount(line) ?? "0", 2) ?? 0n;
  return unscaled(total, 2);
}

// Роли без цен сервер отдаёт сумму null: колонка «Сумма» была бы пустой.
export function seesSums(rows: { total: string | null }[]): boolean {
  return rows.some((row) => row.total !== null);
}

// Ручная цена: человек ввёл цену, и она не равна цене прайса.
export function isManual(line: DraftLine): boolean {
  const price = linePrice(line);
  if (!line.price.trim() || price === null) return false;
  if (line.list_price === null) return true;
  return scaled(price, 2) !== scaled(line.list_price, 2);
}

// Строка для сервера. Пустое количество тоже уходит: сервер отвечает, что не так.
export function lineBody(line: DraftLine) {
  const kept = line.was?.saved ? line.was : undefined;
  const body: Record<"packs" | "quantity" | "price", string | undefined> & {
    product_id: number;
    unit: string;
  } = {
    product_id: line.product_id,
    // Единица, в которой человек видел число: сервер не даст ей смениться молча (T62, круг 86).
    unit: kept?.unit ?? line.unit,
    packs: undefined,
    quantity: undefined,
    price: undefined,
  };
  const amount = cleanNumber(line.amount) || "0";
  if (kept) body.quantity = kept.quantity;
  else if (line.mode === "packs") {
    body.packs = amount;
    // Вес упаковки могли исправить, пока заказ открыт: верно количество, которое видно на экране.
    body.quantity = baseQuantity(line) ?? undefined;
  } else body.quantity = amount;
  if (line.price.trim()) body.price = cleanMoney(line.price);
  return body;
}

// Строки черновика, цена которых в 1С уже другая. Цену ввёл человек — решать нечего.
export function movedLines(lines: DraftLine[], saved: OrderLine[]): DraftLine[] {
  const now = new Set(saved.filter((row) => row.price_now != null).map((row) => row.product_id));
  return lines.filter((line) => now.has(line.product_id) && !line.price.trim());
}

// Прежняя цена остаётся ценой человека: у неё метка «вне прайса», и решает её РОП.
export function keepPrices(lines: DraftLine[], saved: OrderLine[]): DraftLine[] {
  const moved = new Set(movedLines(lines, saved));
  return lines.map((line) =>
    moved.has(line) && line.list_price !== null
      ? { ...line, price: plainNumber(line.list_price, false) }
      : line,
  );
}

// Черновик целиком: так его пишет окно заказа и так же читает ответ сервера.
export type DraftFields = {
  docs: string;
  price_type_id: number | null;
  deferral: string;
  note: string;
};

export function fieldsFrom(order: Order): DraftFields {
  return {
    docs: order.docs,
    price_type_id: order.price_type_id,
    deferral: String(order.deferral_days),
    note: order.note,
  };
}

export function draftBody(lines: DraftLine[], fields: DraftFields) {
  return {
    docs: fields.docs,
    price_type_id: fields.price_type_id,
    deferral_days: Number.parseInt(fields.deferral || "0", 10),
    note: fields.note,
    lines: lines.map(lineBody),
  };
}
export type DraftBody = ReturnType<typeof draftBody>;

// На сервере стоит то, что окно уже отправляло: «2,50» и «2.500» — 1 число, пробелы по краям
// заметки сервер убирает.
export function sameDraft(left: DraftBody, right: DraftBody): boolean {
  const text = (body: DraftBody) =>
    JSON.stringify({
      ...body,
      note: body.note.trim(),
      lines: body.lines.map((line) => [
        line.product_id,
        ...[line.packs, line.quantity, line.price].map((value) => value && Number(value)),
      ]),
    });
  return text(left) === text(right);
}

// Строка остатка 1С под товаром (S35). Свободно меньше нуля — показывается 0. Нет среза — null.
// 2 базы 1С (S69, D-169): «На складе … · с документами …» — менеджер не спрашивает бухгалтерию.
export function stockText(
  line:
    | (Pick<OrderLine, "stock" | "free"> & Partial<Pick<OrderLine, "free_shelf" | "free_docs">>)
    | undefined,
  unit: string,
): string | null {
  if (!line || line.stock === null || line.free === null) return null;
  const zero = (value: string) => (value.startsWith("-") ? "0" : value);
  if (line.free_shelf != null && line.free_docs != null) {
    return t.orders.stockBoth(
      plainNumber(zero(line.free_shelf)),
      plainNumber(zero(line.free_docs)),
      unit,
    );
  }
  return t.orders.stock(plainNumber(line.stock), plainNumber(zero(line.free)), unit);
}

// Строки заказа с сервера → строки для правки. Цена в поле — только ручная цена.
export function draftFrom(order: Order): DraftLine[] {
  return order.lines_items.map((line: OrderLine) => ({
    product_id: line.product_id,
    code: line.code,
    name: line.name,
    price: line.manual && line.price !== null ? plainNumber(line.price, false) : "",
    list_price: line.list_price,
    ...(line.unit_now
      ? {
          unit: line.unit_now,
          pack_base: null,
          pack_label: "",
          mode: "quantity" as const,
          amount: "",
          was: { quantity: line.quantity, unit: line.unit, saved: true },
        }
      : {
          unit: line.unit,
          pack_base: line.pack_base,
          pack_label: line.pack_label,
          mode: line.packs !== null ? ("packs" as const) : ("quantity" as const),
          amount: plainNumber(line.packs ?? line.quantity, false),
        }),
  }));
}

// Новый товар в заказе: 1 упаковка, если упаковка есть. Иначе 1 базовая единица.
export function lineFrom(product: OrderProduct): DraftLine {
  return {
    product_id: product.id,
    code: product.code,
    name: product.name,
    unit: product.unit,
    pack_base: product.pack_base,
    pack_label: product.pack_label,
    mode: product.pack_base ? "packs" : "quantity",
    amount: "1",
    price: "",
    list_price: product.price,
  };
}

// Кнопки «−» и «+» у количества. Счёт точный: 1,3 − 1 = 0,3. Меньше нуля и до нуля не опускают:
// строку убирает крестик. Не число: «+» ставит 1.
export function stepAmount(text: string, by: 1 | -1): string {
  const next = (scaled(text, 3) ?? 0n) + BigInt(by) * 1000n;
  return next > 0n ? plainNumber(unscaled(next, 3), false) : text;
}

// Товар уже в заказе: количество растёт на 1, вторая строка не появляется.
export function addLine(lines: DraftLine[], product: OrderProduct): DraftLine[] {
  const known = lines.find((line) => line.product_id === product.id);
  if (!known) return [...lines, lineFrom(product)];
  return lines.map((line) => {
    if (line !== known) return line;
    const amount = scaled(line.amount, 3);
    return amount === null
      ? line
      : { ...line, amount: plainNumber(unscaled(amount + 1000n, 3), false) };
  });
}

// Товара не хватает (S35): свободный остаток меньше количества строки. Среза нет — false.
export function isShort(line: Pick<OrderLine, "free" | "quantity"> | undefined): boolean {
  if (!line || line.free === null) return false;
  if (line.free.startsWith("-")) return true;
  const free = scaled(line.free, 3);
  const need = scaled(line.quantity, 3);
  return free !== null && need !== null && free < need;
}

// Длинный заказ (T62, круг 67): 120 товаров — 25 экранов. Число товаров и сумма стоят на виду,
// а к строке, на которую ругается проверка, ведёт кнопка.
export const MANY_LINES = 5;
// «шт», «шт.» и «Шт» — 1 единица.
const unitKey = (unit: string) => unit.trim().toLowerCase().replace(/\.$/, "");
const WRONG: Record<string, (row: OrderLine) => boolean> = {
  product_gone: (row) => row.gone === true,
  no_price: (row) => row.price === null,
  no_price_type: (row) => row.price === null,
  manual_price: (row) => row.manual && row.price !== null,
  price_changed: (row) => row.price_now != null,
  unit_changed: (row) => row.unit_now != null,
  whole_pieces: (row) => unitKey(row.unit) === "шт" && !Number.isInteger(Number(row.quantity)),
  stock_short: isShort,
};
// Первая строка, о которой говорит проверка. Заказ короткий — строка и так на экране.
export function wrongLine(code: string, rows: OrderLine[]): OrderLine | undefined {
  return rows.length > MANY_LINES && WRONG[code] ? rows.find(WRONG[code]) : undefined;
}

// Замена (S35): товар строки меняется на замену, количество в базовой единице то же.
// Замена уже есть в заказе: строка уходит, её количество прибавляется к строке замены.
// Замену считают в другой единице: 100 кг не равно 100 шт (T62, круг 86). Число вводит человек.
export function replaceLine(
  lines: DraftLine[],
  index: number,
  product: OrderProduct,
  quantity: string,
): DraftLine[] {
  const need = scaled(quantity, 3) ?? 0n;
  const at = lines.findIndex((line, place) => place !== index && line.product_id === product.id);
  const from = lines[index].unit;
  if (unitKey(from) !== unitKey(product.unit)) {
    const was = { quantity, unit: from, saved: false };
    return lines.flatMap((line, place) => {
      if (place === index)
        return at < 0 ? [{ ...lineFrom(product), mode: "quantity", amount: "", was }] : [];
      return [place === at ? { ...line, was } : line];
    });
  }
  if (at < 0) {
    return lines.map((line, place) =>
      place === index
        ? { ...lineFrom(product), mode: "quantity", amount: plainNumber(unscaled(need, 3), false) }
        : line,
    );
  }
  const known = scaled(baseQuantity(lines[at]) ?? "0", 3) ?? 0n;
  return lines.flatMap((line, place) => {
    if (place === index) return [];
    if (place !== at) return [line];
    return [{ ...line, mode: "quantity", amount: plainNumber(unscaled(known + need, 3), false) }];
  });
}

// Шаги воронки для этого заказа: предоплата — оплата до отгрузки, отсрочка — после.
export function stepsOf(order: Pick<Order, "deferral_days">): string[] {
  const tail = order.deferral_days > 0 ? ["shipment", "payment"] : ["payment", "shipment"];
  return ["draft", "check", "reserve", "documents", ...tail, "closed"];
}

// Шаг пройден, идёт или впереди.
export function stepState(steps: string[], current: string, step: string): "done" | "now" | "next" {
  if (current === "closed") return "done";
  const at = steps.indexOf(current);
  const index = steps.indexOf(step);
  if (index < at) return "done";
  return index === at ? "now" : "next";
}

// Клиент отказался от заказа, товара или сделки: по этой причине он и товара уже не ждёт (D-327).
// «Нет товара», «Нет документов», «Нет связи», дубль и ошибка — ждёт дальше.
const WAITS_OVER = [
  ...["client_refused", "price", "term"],
  ...["quality", "stayed_with_supplier", "not_target"],
];
export const waitsOver = (reason: string): boolean => WAITS_OVER.includes(reason);

// Почему заказ не ушёл: запреты словами, а не «есть запрет». Блок «Проверка заказа» на телефоне
// лежит ниже экрана, и человек читал общий отказ.
export function blockText(checks: OrderCheck[]): string {
  const why = checks.filter((item) => item.level === "block").map(checkText);
  return why.length > 0 ? t.orders.blocked(why.join(" ")) : t.errors.order_blocked;
}

// Текст строки проверки. Долг, лимит и сумма просрочки идут как деньги: «500 000 ₸».
export function checkText(item: OrderCheck): string {
  const shown = {
    ...item,
    debt: item.debt === undefined ? undefined : money(item.debt),
    limit: item.limit === undefined ? undefined : money(item.limit),
    sum: item.sum === undefined ? undefined : money(item.sum),
    at: item.at ? formatMoment(item.at) : undefined,
  };
  return t.orderChecks[item.code]?.(shown) ?? item.code;
}

// Сальдо клиента в 1С строками карточки (T71). Базы не складываем: вторая ведёт весь товар, а
// оплаты стоят в обеих. Минус — аванс клиента. 1С о долге молчит — строк нет: это не «0 ₸».
export function onecDebts(
  data: Pick<ClientOrders, "onec_debt" | "onec_debt_second">,
): { label: string; sum: string }[] {
  const line = (sum: string | null | undefined, words: { debt: string; advance: string }) =>
    sum === null || sum === undefined
      ? []
      : Number(sum) < 0
        ? [{ label: words.advance, sum: money(sum.replace("-", "")) }]
        : [{ label: words.debt, sum: money(sum) }];
  return [
    ...line(data.onec_debt, t.orders.onecDebt),
    ...line(data.onec_debt_second, t.orders.onecDebtSecond),
  ];
}

// По 1С клиент должен больше, чем по заказам CRM.
export const owesMore = (data: ClientOrders) =>
  Math.max(Number(data.onec_debt ?? 0), Number(data.onec_debt_second ?? 0)) > Number(data.debt);

// Повод стоит в окне решения РОП: всё, что не «факт», и долг по 1С — он влияет на решение.
export const decides = (item: OrderCheck) => item.level !== "info" || item.code === "onec_debt";

// Итог проверки: block сильнее approval, approval сильнее info.
export function checkLevel(checks: { level: string }[]): "block" | "approval" | "ok" {
  if (checks.some((item) => item.level === "block")) return "block";
  if (checks.some((item) => item.level === "approval")) return "approval";
  return "ok";
}

// Строка итога накладной в 1С (S10): ждёт обмена, создаётся, создана с номером, отказ с причиной.
// База — в начале строки: «Накладная в 1С» или «Накладная во второй базе 1С» (T43).
export function onecSaleText(sale: OnecSale): string {
  const s = t.orders.onecSale;
  const label = s.label[sale.base] ?? s.label.main;
  if (sale.gone) return s.gone(label, sale.number);
  if (sale.left) return s.left(label, sale.number);
  if (sale.old) return s.old(label, sale.number);
  if (sale.status === "done" && sale.posted) return s.posted(label, sale.number);
  if (sale.status === "done" && sale.error_text)
    return s.notPosted(label, sale.number, sale.error_text);
  if (sale.status === "done") return s.done(label, sale.number);
  if (sale.status === "failed")
    return s.failed(label, s.reasons[sale.error] ?? s.reasons.onec_refused);
  return s[sale.status](label);
}

const IDLE = ["draft", "cancelled", "closed"];
const LATE_FORM = 15 * 60_000;

// Счёт на оплату в 1С (T88): что с ним, пока готовый файл не лёг в заказ. Файл лежит, клиент
// заплатил или заказ отменён — сказать о счёте нечего, строка пустая.
export function onecBillText(
  order: Pick<Order, "stage" | "files" | "paid_at" | "onec_bill">,
): string {
  const { onec_bill: bill } = order;
  const b = t.orders.onecBill;
  if (!bill || order.paid_at || IDLE.includes(order.stage)) return "";
  if (bill.status === "queued" || bill.status === "taken") return b[bill.status];
  if (bill.status === "failed") {
    const s = t.orders.onecSale.reasons;
    return b.failed(b.reasons[bill.error] ?? s[bill.error] ?? s.onec_refused);
  }
  const papers = order.files.filter((file) => file.kind === "invoice");
  if (bill.old) return papers.length > 0 ? "" : b.old(bill.number);
  if (papers.some((file) => !file.outdated)) return "";
  // Форму печатает ПК с 1С. Нет её дольше 3 обменов — человек кладёт файл сам.
  const late = bill.done_at !== null && now().getTime() - Date.parse(bill.done_at) > LATE_FORM;
  return late ? b.lost(bill.number) : b.done(bill.number);
}

// Счёт в пути: звать к накладной раньше оплаты незачем.
// У клиента 2 покупателя 1С и больше, а на кого документы, ещё не сказали (D-331).
export const needsBuyer = (order: Pick<Order, "onec_buyers">): boolean =>
  (order.onec_buyers ?? []).length > 0 && !order.onec_buyers?.some((row) => row.picked);

export const billOnTheWay = (order: Pick<Order, "onec_bill">): boolean =>
  ["queued", "taken"].includes(order.onec_bill?.status ?? "");

// Окно ждёт чужую работу: файл ещё уходит клиенту, коннектор не создал накладную или счёт или
// создал, а форма в заказ не легла.
export function awaitsWork(
  order: Pick<
    Order,
    "stage" | "files" | "paid_at" | "onec_sale" | "onec_sale_second" | "onec_bill"
  >,
): boolean {
  if (order.files.some((file) => ["queued", "pending"].includes(file.state))) return true;
  if (IDLE.includes(order.stage)) return false;
  const bill = order.onec_bill;
  if (onecBillText(order) && bill?.status !== "failed" && !bill?.old) return true;
  const sales = [order.onec_sale, order.onec_sale_second].filter((sale) => sale != null);
  const paper = order.files.some((file) => file.kind === "waybill" && !file.outdated);
  return sales.some(
    ({ status, gone }) =>
      status === "queued" || status === "taken" || (status === "done" && !gone && !paper),
  );
}

// Главное действие окна заказа (T62): шаг, который двигает этап. Нет права на шаг этапа —
// первое из складских и денежных действий роли. Нет и их — главного действия нет.
const STAGE_STEPS: Record<string, string[]> = {
  draft: ["submit"],
  check: ["approve"],
  // Предоплата: клиент платит по счёту. Отсрочка: товар едет с накладной (T88).
  reserve: ["upload", "onec_bill", "onec_sale"],
  // «Менеджер отправляет документы клиенту»: сначала сама отправка, «Документы у клиента» — для
  // бумаги с водителем. На телефоне отправка стояла в самом низу окна (T62, круг 73).
  documents: ["deliver", "handed"],
  payment: ["pay"],
  // Не собран — сначала «Собран»: метка заказа зовёт собрать, и кнопка та же (T62, круг 49).
  shipment: ["pack", "ship"],
  cancelled: ["apart"],
};
const CREDIT_RESERVE = ["upload", "onec_sale", "onec_bill"];
const ANY_STEPS = ["pack", "ship", "pay"];

// Действия окна: к действиям роли с сервера «Отправить клиенту» на этапе «Документы».
export function windowActions(order: Pick<Order, "stage" | "actions" | "files">): string[] {
  const { actions } = order;
  const ready = order.stage === "documents" && papersOf(order.files).length > 0;
  return ready && actions.includes("send") ? ["deliver", ...actions] : actions;
}

const BUYER_SET = "orders.onec_buyer_set";
// Что изменилось с тех пор, как сделали документы (D-304): состав или покупатель 1С (D-331). null — документы на нынешний состав.
export function cutsOf(order: Pick<Order, "files" | "history" | "onec_sale">): OrderEvent[] | null {
  const old = order.files.filter((item) => item.outdated);
  const papers = papersOf(order.files);
  // Новый документ того же вида уже лежит: прежний никого не смутит.
  const stale = old.filter((item) => !papers.some((paper) => paper.kind === item.kind));
  if (stale.length === 0 && !order.onec_sale?.old) return null;
  const since = stale.map((item) => item.added_at).sort()[0] ?? "";
  // Покупателя меняли 3 раза — говорит последний выбор.
  const buyer = order.history.find((row) => row.action === BUYER_SET);
  const said = (row: OrderEvent) => row.cut || row === buyer;
  return order.history.filter((row) => said(row) && row.at > since).reverse();
}

// Что сказать кладовщику о коробке, собранной до изменения или отмены заказа (D-307), и о листе
// сборки, который он мог напечатать раньше. null — говорить не о чем.
export function boxNote(
  order: Pick<Order, "stage" | "actions" | "box" | "changed_at">,
): { title: string; moves: string[] } | null {
  const b = t.orders.box;
  const { box, stage } = order;
  if (!box) {
    if (!order.changed_at || !order.actions.includes("pack")) return null;
    return { title: b.sheet(formatMoment(order.changed_at)), moves: [] };
  }
  if (stage === "cancelled")
    return { title: box.apart_at ? b.apart(formatMoment(box.apart_at)) : b.cancelled, moves: [] };
  if (stage === "draft" || stage === "check") return { title: b.waits, moves: [] };
  // «Собран» уже отмечен и ждёт связи: просить о нём ещё раз не нужно.
  if (order.actions.includes("unpack")) return null;
  const moves = box.moves.map((row) => {
    const less = row.quantity.startsWith("-");
    const amount = less ? row.quantity.slice(1) : row.quantity;
    const [all, pack] = [scaled(amount, 3) ?? 0n, scaled(row.pack || "0", 3) ?? 0n];
    const quantity =
      pack > 0n && all % pack === 0n
        ? t.orders.packsLine(
            String(all / pack),
            formatQty(row.pack, row.unit),
            plainNumber(amount),
            row.unit,
          )
        : formatQty(amount, row.unit);
    return less ? b.take(row.name, quantity) : b.put(row.name, quantity);
  });
  return { title: moves.length > 0 ? b.repack : b.same, moves };
}

// Товар заказа больше не держат, или коробка стоит дольше срока (D-306): тому, кто продлевает.
export function holdNote(
  order: Pick<Order, "actions" | "reserve_released" | "reserved_until" | "packed_at" | "paid_at">,
): string {
  if (!order.actions.includes("extend")) return "";
  if (order.reserve_released) return t.orders.hold.released;
  const late = order.reserved_until !== null && new Date(order.reserved_until) < now();
  return late && order.packed_at && !order.paid_at ? t.orders.hold.box : "";
}

// Документы 1С, которые можно отправить клиенту: на прежний состав заказа не годятся (D-304).
export function papersOf(files: OrderFile[]): OrderFile[] {
  return files.filter((item) => item.kind !== "order" && !item.outdated);
}

// Документы сделаны: новый состав заказа их обесценит.
export function hasPapers(order: Pick<Order, "files" | "onec_sale" | "onec_bill">): boolean {
  const made = [order.onec_sale, order.onec_bill].some((paper) =>
    ["taken", "done"].includes(paper?.status ?? ""),
  );
  return made || papersOf(order.files).length > 0;
}

// Строка заказа с меньшим количеством (D-304): что останется и сколько станет стоить заказ.
// Не число, больше прежнего или последний товар в ноль — null.
export function lessPlan(
  order: Pick<Order, "lines_items" | "total">,
  line: OrderLine,
  text: string,
) {
  const left = scaled(text, 3);
  const was = scaled(line.quantity, 3) ?? 0n;
  if (left === null || left >= was) return null;
  if (left === 0n && order.lines_items.length === 1) return null;
  const amount = rounded(left * (scaled(line.price ?? "0", 2) ?? 0n), 3);
  const pack = line.pack_base ? scaled(line.pack_base, 3) : null;
  const cut = (scaled(line.amount ?? "0", 2) ?? 0n) - amount;
  return {
    left: unscaled(left, 3),
    rest: unscaled(was - left, 3),
    none: left === 0n,
    // Целых упаковок. Пусто — упаковку пришлось бы вскрыть. null — товар без упаковки.
    packs: pack ? (left % pack === 0n ? String(left / pack) : "") : null,
    cut: unscaled(cut, 2),
    total: unscaled((scaled(order.total ?? "0", 2) ?? 0n) - cut, 2),
  };
}

// credit — заказ с отсрочкой: деньги придут после отгрузки, и до неё «Оплата получена» главной не
// бывает. Бухгалтер видел её зелёной в день сборки (T62, круг 74).
export function mainAction(stage: string, actions: string[], credit = false): string | null {
  const later = ANY_STEPS.filter((step) => !credit || step !== "pay");
  const own = credit && stage === "reserve" ? CREDIT_RESERVE : (STAGE_STEPS[stage] ?? []);
  const steps = [...own, ...later];
  return steps.find((step) => actions.includes(step)) ?? null;
}

// Возврат на всю сумму: заказ не оплачен, но клиент больше не должен (T78).
export const payNothing = (order: Pick<OrderRow, "left_sum">): boolean =>
  Boolean(order.left_sum) && Number(order.left_sum) === 0;

// Клиент обещал платить до due_on, а деньги не пришли.
export const payLate = (order: Pick<OrderRow, "stage" | "due_on" | "left_sum">): boolean =>
  order.stage === "payment" &&
  order.due_on !== null &&
  order.due_on < today() &&
  !payNothing(order);

// Когда и куда везти заказ (T75). Уехал или отменён — о дне уже не говорим.
type Shipping = Pick<OrderRow, "stage" | "shipped" | "ship_on" | "ship_way" | "ship_to">;
const leaves = (order: Shipping): boolean =>
  !order.shipped && order.stage !== "cancelled" && order.stage !== "closed";
// mark — короткая метка в списке, без «Отгрузка» словами. Заглавную букву метке даёт .badge.
export const shipDay = (order: Shipping, mark = false): string =>
  order.ship_on && leaves(order)
    ? t.orders.shipping[mark ? "mark" : "on"](formatDate(order.ship_on))
    : "";
export const shipLate = (order: Shipping): boolean =>
  leaves(order) && order.ship_on !== null && order.ship_on < today();
export function shipPlace(order: Shipping): string {
  if (order.ship_way === "pickup") return t.orders.shipping.pickup;
  return order.ship_way === "delivery" ? t.orders.shipping.place(order.ship_to) : "";
}

// Остаток долга, когда клиент должен не всю сумму (T78). Должен всю или ничего — пусто.
export function payLeft(order: Pick<OrderRow, "left_sum">): string {
  return order.left_sum ? money(order.left_sum) : "";
}

// Метка о долге: «остаток 20 000 ₸», «платить нечего», «товар вернули». Должен всю сумму — пусто.
export function leftMark(order: Pick<OrderRow, "stage" | "left_sum">): string {
  if (payNothing(order)) return order.stage === "closed" ? t.orders.goodsBack : t.orders.payNone;
  return order.left_sum ? t.orders.payLeft(payLeft(order)) : "";
}

// Из чего вышел остаток: «Оплачено 40 ₸, возврат или скидка в 1С 10 ₸, осталось 50 ₸.»
export function payParts(order: Pick<OrderRow, "total" | "paid_sum" | "left_sum">): string {
  const left = payLeft(order);
  const paid = Number(order.paid_sum ?? 0);
  const cut = Number(order.total) - paid - Number(order.left_sum);
  const sum = (value: number) => (value > 0 ? money(String(value)) : "");
  return left && t.orders.payPart(sum(paid), sum(cut), left);
}

// Подсказка под лентой шагов. У отсрочки срок оплаты стоял внизу окна, в свойствах заказа.
// Кладовщику (он не видит сумм) — его дело: «Накладную в 1С формирует кнопка» он не нажимает.
export function stageHint(
  order: Pick<Order, "stage" | "due_on" | "left_sum"> &
    Partial<Pick<Order, "total" | "packed_at" | "shipped" | "reserve_released">>,
): string {
  if (order.total === null && ["reserve", "documents", "payment"].includes(order.stage)) {
    if (order.shipped) return t.orders.storeHint.shipped;
    return t.orders.storeHint[order.packed_at ? "packed" : "pick"];
  }
  // «Товар в резерве» спорило бы с записью «Резерв снят» (D-306).
  if (order.stage === "reserve" && order.reserve_released) return t.orders.hold.papers;
  if (order.stage === "payment" && payNothing(order)) return t.orders.payNothing;
  if (order.stage === "closed" && payNothing(order)) return t.orders.closedBack;
  if (order.stage !== "payment" || !order.due_on) return t.orderStageHints[order.stage];
  const day = formatDate(order.due_on);
  return payLate(order) ? t.orders.payLate(day) : t.orders.payTill(day);
}

// Напоминание об оплате: сумма заказа или остаток, если часть клиент уже заплатил.
export function payDraft(order: Order): string {
  const left = payLeft(order);
  const sum = left ? t.orders.payLeft(left) : money(order.total ?? "");
  return t.orders.payDraft(order.id, sum, formatDate(order.due_on));
}

// Вид документа 1С, который кладут в заказ первым. Счёт нужен предоплате; у отсрочки и после счёта
// это накладная.
export const nextFileKind = (order: Pick<Order, "deferral_days" | "files">): string =>
  order.deferral_days > 0 || papersOf(order.files).some((item) => item.kind === "invoice")
    ? "waybill"
    : "invoice";

// Имя документа заказа с его видом. Имя из 1С вид уже называет: «Расходная накладная 4774.pdf».
export function fileTitle(file: { kind: string; name: string }): string {
  const kind = t.orderFileKinds[file.kind] ?? file.kind;
  const named = file.name.toLowerCase().includes(kind.toLowerCase());
  return named ? file.name : `${kind}: ${file.name}`;
}

// Пустой список заказов: поиск и фильтр ничего не нашли или заказов ещё нет.
// Совет «Создайте заказ» видит тот, у кого есть кнопка «Новый заказ».
export function emptyOrders(filtered: boolean, canAdd: boolean): { title: string; hint?: string } {
  if (filtered) return { title: t.orders.nothingFound };
  return { title: t.orders.empty, hint: canAdd ? t.orders.emptyHint : undefined };
}

// Что с товаром заказа, которого не было (T62, круг 74): худшее состояние строк «товара нет».
// Правило то же, что на сервере (orders._mark_supply): ждёт закупщика → едет → пришёл.
// waiting — строки, отметка которых ждёт связи: сервер о них ещё не знает.
export function supplyOf(
  lines: Pick<OrderLine, "id" | "missing" | "purchase_ordered_at" | "purchase_received">[],
  waiting: Set<number | undefined>,
): Supply {
  const short = lines.filter((line) => line.missing);
  if (short.length === 0) return "";
  if (short.some((line) => waiting.has(line.id))) return "wait";
  if (short.every((line) => line.purchase_received)) return "came";
  return short.every((line) => line.purchase_received || line.purchase_ordered_at)
    ? "ordered"
    : "wait";
}
