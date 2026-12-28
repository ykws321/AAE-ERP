import { Fragment, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  Ban,
  Check,
  ClipboardCheck,
  CloudOff,
  Copy,
  FileOutput,
  FileText,
  FileUp,
  Minus,
  PackageCheck,
  PackageOpen,
  PackageX,
  Plus,
  RotateCcw,
  Search,
  Send,
  Timer,
  Truck,
  Wallet,
  X,
  ReceiptText,
} from "lucide-react";
import { askFirst } from "../ask";
import { browserStore as storage } from "../browser";
import { ApiError, getJson, isChanged, postJson, upload } from "../api";
import type { Me } from "../api";
import { DOT, formatDate, formatMoment, formatMoney, formatQty, plainNumber } from "../format";
import {
  afterMove,
  cardFault,
  problemText,
  useAgain,
  useCardClosed,
  usePickedInView,
  useSearch,
  PICK,
} from "../hooks";
import { useGuide } from "../guide";
import { fileLook, opensInTab } from "../links";
import {
  isNoLink,
  keep,
  OUTBOX_EVENT,
  pendingFor,
  QUEUED,
  readBox,
  waits,
  withMarks,
} from "../outbox";
import type { Mark, MarkBody, MarkPath } from "../outbox";
import {
  MANY_LINES,
  addLine,
  baseQuantity,
  checkLevel,
  blockText,
  checkText,
  decides,
  billOnTheWay,
  cutsOf,
  draftBody,
  draftFrom,
  fieldsFrom,
  fileTitle,
  hasPapers,
  isManual,
  isShort,
  keepPrices,
  lineAmount,
  loadOrdersSetup,
  mainAction,
  money,
  movedLines,
  needsBuyer,
  nextFileKind,
  onecBillText,
  onecSaleText,
  orderSum,
  papersOf,
  payDraft,
  payLate,
  payParts,
  replaceLine,
  sameDraft,
  awaitsWork,
  boxNote,
  holdNote,
  stageHint,
  stepAmount,
  stepState,
  stepsOf,
  stockText,
  supplyOf,
  windowActions,
  wrongLine,
} from "../orders";
import type { DraftBody, DraftFields, DraftLine } from "../orders";
import { OpenClient } from "../nav";
import { canWrite } from "../rights";
import { t } from "../strings";
import type {
  Addressee,
  Claim,
  ClaimPage,
  ClientOrders,
  OnecSale,
  Order,
  OrderEvent,
  OrderLine,
  OrderProduct,
  OrdersSetup,
  OrderSubstitute,
  ClientWait,
  WaitingItem,
} from "../types";
import { nameText } from "../dialogName";
import {
  ActionBar,
  ErrorLine,
  FaultLine,
  FilePick,
  ForeignTypes,
  GoneProduct,
  KeptOption,
  LongText,
  Modal,
  MoneyInput,
  OnecLate,
  Reading,
  SearchCut,
  SearchNote,
} from "../ui";
import { UndoRow } from "../UndoBar";
import type { Fault } from "../ui";
import type { Action } from "../ui";
import { Companions, LineDemand, LostWindow } from "./Demand";
import { useWaitQuestion } from "./waitQuestion";
import OrderPay from "./OrderPay";
import { ClaimStart, ClaimWindow } from "./Claims";
import ClientName from "./ClientName";
import { ShipForm, ShipLine } from "./ShipPart";
import RecipientField from "./RecipientField";
import OrderQuality, { QualityForm } from "./OrderQuality";
import ReduceForm from "./ReduceForm";
import BuyerForm, { BuyerLine } from "./BuyerForm";
import type { BuyerStep } from "./BuyerForm";
import WriteButton from "./WriteButton";

const API = "/api/v1/orders";
const o = t.orders;
const box = t.stock.outbox;

// Текст отметки склада для очереди без связи (S64).
function markLabel(order: Order, path: MarkPath, body: MarkBody): string {
  if (path === "/packed") return box.packed(body.packed !== false);
  const line = order.lines_items.find((item) => item.id === body.line_id);
  return box.missing(line?.position ?? "?", body.missing !== false);
}

// Шаги воронки: пройдено, сейчас, впереди. Отменённый заказ показывает 1 метку.
function Steps({ order }: { order: Order }) {
  // Телефон: лента шагов прокручивается к текущему шагу.
  const strip = usePickedInView<HTMLOListElement>(order.stage);
  if (order.stage === "cancelled") {
    return (
      <p className="order-cancelled" role="status">
        {o.cancelled(t.orderCancel[order.cancel_reason] ?? order.cancel_reason)}
        {order.cancel_note && `\u00a0— ${order.cancel_note}`}
      </p>
    );
  }
  const steps = stepsOf(order);
  return (
    <>
      <ol className="order-steps" aria-label={o.steps} ref={strip}>
        {steps.map((step) => {
          const state = stepState(steps, order.stage, step);
          return (
            <li key={step} className={`order-step ${state}`}>
              {/* У закрытого заказа пройдены все шаги: лента встаёт на последнем, а не в начале. */}
              <span aria-current={step === order.stage ? "step" : undefined}>
                {state === "done" && <Check aria-hidden="true" />}
                {t.orderStages[step]}
              </span>
            </li>
          );
        })}
      </ol>
      {payParts(order) && <p className="num">{payParts(order)}</p>}
      {/* Отмену попросили: «Склад собирает заказ» уже неправда (D-305). */}
      {!order.refund_asked && (
        <p className={payLate(order) ? "late-line num" : "muted num"}>{stageHint(order)}</p>
      )}
    </>
  );
}

// Строка заказа встаёт посередине окна и подсвечена, пока человек не нажмёт дальше. Курсор в поле
// не ставим: на телефоне клавиатура закрыла бы строку.
function showLine(id: number) {
  const line = document.querySelector<HTMLElement>(`dialog[open] [data-line="${id}"]`);
  line?.scrollIntoView({ block: "center" });
  line?.focus({ preventScroll: true });
}

function Checks({ order }: { order: Order }) {
  const { checks } = order;
  const draft = order.stage === "draft";
  const waits = order.stage === "check";
  const found = checkLevel(checks);
  // РОП согласовал — причины остаются записью, а не предупреждением: бухгалтер и склад читали
  // оранжевое «РОП ещё не утвердил» у согласованного заказа (T62, круг 73).
  const agreed = !draft && !waits && found === "approval";
  const level = agreed ? "ok" : found;
  // Черновик: что будет после отправки. Заказ у РОП: проверка на сейчас, а не на день отправки.
  const summary = draft
    ? level === "block"
      ? o.checksBlock
      : level === "approval"
        ? o.checksApproval
        : o.checksOk
    : waits
      ? { block: o.checksWaitBlock, approval: o.checksWaitApproval, ok: o.checksWaitOk }[level]
      : agreed
        ? o.checksApproved
        : o.checksDoneOk;
  return (
    <section className={`order-checks ${level}`} aria-label={o.checks}>
      <h3>{o.checks}</h3>
      <p>{summary}</p>
      {checks.length > 0 && (
        <ul>
          {checks.map((item) => {
            const row = wrongLine(item.code, order.lines_items);
            return (
              <li key={item.code} className={agreed ? "info" : item.level}>
                <span className="badge">{t.orderLevels[item.level]}</span>
                <span>
                  {checkText(item)}{" "}
                  {row && (
                    <button
                      type="button"
                      className="link"
                      title={o.showLineHint(row.name)}
                      onClick={() => showLine(row.product_id)}
                    >
                      {o.showLine}
                    </button>
                  )}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

// Поиск товара для строки заказа: цена — тип цены заказа.
function ProductSearch(props: {
  priceType: number | null;
  docs: string;
  onPick: (row: OrderProduct) => void;
}) {
  const [text, setText] = useState("");
  const search = useSearch(
    text,
    (q) =>
      getJson<OrderProduct[]>(`${API}/products`, {
        q,
        price_type_id: props.priceType ?? undefined,
        docs: props.docs,
      }),
    `${props.priceType}|${props.docs}`,
  );
  return (
    <div className="order-search">
      <label className="search">
        <Search aria-hidden="true" />
        <input
          type="search"
          value={text}
          placeholder={o.productSearch}
          aria-label={o.addProduct}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      <SearchNote search={search} none={t.lookup.noProduct} />
      {search.rows.length > 0 && (
        <ul className="order-found">
          {search.rows.map((row) => (
            <li key={row.id}>
              <button
                type="button"
                onClick={() => {
                  props.onPick(row);
                  setText("");
                }}
              >
                <Plus aria-hidden="true" />
                <span>
                  <b>{row.name}</b>
                  <small className="num">
                    {[row.code, row.pack_label && o.packLabel(row.pack_label), row.group]
                      .filter(Boolean)
                      .join(DOT)}
                  </small>
                  {stockText(row, row.unit) && (
                    <small className="order-line-stock num">{stockText(row, row.unit)}</small>
                  )}
                </span>
                <span className="num order-found-price">
                  {row.price
                    ? money(row.price)
                    : props.priceType === null
                      ? o.pickPriceType
                      : o.noListPrice}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <SearchCut search={search} limit={PICK.products} />
    </div>
  );
}

// Черновик: правка сохраняется сама через 0,6 с после последнего ввода. Нет связи — запись
// повторяется реже: следующая правка человека не ждёт.
const SAVE_MS = 600;
const RETRY_MS = 5000;

function DraftEditor(props: {
  order: Order;
  setup: OrdersSetup;
  // Время правки заказа, который видит человек (D-236).
  seenRef: { current: string };
  onSaved: (order: Order) => void;
  // Заказ изменили в другом окне: окно берёт свежий состав.
  onChanged: (order: Order, why: string) => void;
  // Лист ожидания сменился здесь: окно отмены спрашивает о тех же записях (D-327).
  onWaits: (change: (rows: ClientWait[]) => ClientWait[]) => void;
  // failed: чем кончилось последнее сохранение. Текст отказа стоит в полосе действий окна.
  registerFlush: (flush: () => Promise<boolean>, failed: string) => void;
}) {
  const { order } = props;
  const [lines, setLines] = useState<DraftLine[]>(() => draftFrom(order));
  const [fields, setFields] = useState<DraftFields>(() => fieldsFrom(order));
  // Убранная строка и её место: крестик стоит рядом с ценой, промах терял количество (D-237).
  const [removed, setRemoved] = useState<{ row: DraftLine; index: number } | null>(null);
  const [frequent, setFrequent] = useState<ClientOrders["frequent"]>([]);
  // Лист ожидания клиента (S35): товары, о поступлении которых менеджер уже попросил.
  const [waiting, setWaiting] = useState<WaitingItem[]>([]);
  const [lost, setLost] = useState<OrderLine | null>(null);
  // «Взять новые цены»: сервер берёт цену 1С заново. Прежние строки — чтобы вернуться.
  const fresh = useRef(false);
  const [taken, setTaken] = useState<DraftLine[] | null>(null);
  const [demandBusy, setDemandBusy] = useState(false);
  const [state, setState] = useState<"idle" | "dirty" | "saving" | "saved">("idle");
  const [error, setError] = useState("");
  // Товар строки, где не прошли замена или «Сообщить о поступлении».
  const [fault, setFault] = useState<Fault>(null);
  const turn = useRef(0);
  const latest = useRef({ lines, fields });
  const saving = useRef<Promise<boolean>>(Promise.resolve(true));
  // Записи без ответа: одна из них могла дойти. Тогда заказ изменило это же окно.
  const unanswered = useRef<DraftBody[]>([]);
  // Пауза до записи. null — отказ по существу: повтор ничего не изменит, ждём правку человека.
  const pause = useRef<number | null>(SAVE_MS);
  const replaced = useRef(false);
  // Версия, с которой начат этот черновик. Редактор ушёл с экрана — его последняя запись идёт
  // с ней же, а не с версией свежего заказа, и окну уже ничего не говорит.
  const base = useRef(order.updated_at);
  const gone = useRef(false);
  const { seenRef, onSaved, onChanged } = props;
  const wrote = useCallback(
    (version: string) => {
      base.current = version;
      if (!gone.current) seenRef.current = version;
    },
    [seenRef],
  );

  useEffect(() => {
    let active = true;
    getJson<ClientOrders>(`${API}/clients/${order.client_id}`)
      .then((data) => active && setFrequent(data.frequent))
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [order.client_id]);

  useEffect(() => {
    let active = true;
    getJson<WaitingItem[]>("/api/v1/demand/waiting", { client_id: order.client_id })
      .then((rows) => active && setWaiting(rows))
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [order.client_id]);

  const write = useCallback(async (): Promise<Order> => {
    const url = `${API}/${order.id}`;
    const body = draftBody(latest.current.lines, latest.current.fields);
    for (;;) {
      try {
        return await postJson<Order>(url, { ...body, fresh_prices: fresh.current }, base.current);
      } catch (problem) {
        if (isNoLink(problem) && !unanswered.current.some((row) => sameDraft(row, body)))
          unanswered.current.push(body);
        const moved = problem instanceof ApiError && problem.code === "bad_stage";
        if ((!isChanged(problem) && !moved) || gone.current) throw problem;
        const fresh = await getJson<Order>(url);
        const now = draftBody(draftFrom(fresh), fieldsFrom(fresh));
        if (moved || !unanswered.current.some((row) => sameDraft(row, now))) {
          replaced.current = true;
          if (!gone.current) onChanged(fresh, moved ? t.stepGone : o.changedElsewhere);
          throw problem;
        }
        // Прошлая запись этого же окна дошла, а её ответ потерялся: пишем дальше.
        wrote(fresh.updated_at);
      }
    }
  }, [order.id, wrote, onChanged]);

  // Записи идут по очереди: вторая ждёт ответа первой. Иначе старая правка пришла бы последней.
  const save = useCallback((): Promise<boolean> => {
    if (replaced.current) return Promise.resolve(false);
    const mine = ++turn.current;
    setState("saving");
    const job = saving.current.then(async () => {
      if (mine !== turn.current) return true; // уйдёт более поздняя правка
      if (replaced.current) return false;
      try {
        const saved = await write();
        wrote(saved.updated_at);
        unanswered.current = [];
        fresh.current = false;
        if (mine !== turn.current || gone.current) return true;
        // Ввод человека остаётся. С сервера приходят цены прайса нового типа цен.
        const prices = new Map(saved.lines_items.map((row) => [row.product_id, row.list_price]));
        setLines((current) =>
          current.map((row) =>
            prices.has(row.product_id) ? { ...row, list_price: prices.get(row.product_id)! } : row,
          ),
        );
        setError("");
        // Пока ответ шёл, человек правил дальше: эта правка ещё не записана.
        setState((now) => (now === "saving" ? "saved" : now));
        onSaved(saved);
        return true;
      } catch (problem) {
        if (mine === turn.current && !replaced.current && !gone.current) {
          pause.current = problem instanceof ApiError && !waits(problem) ? null : RETRY_MS;
          setError(problemText(problem));
          setState("dirty");
          // Товар сняли, пока черновик открыт: свежий заказ помечает строку (GoneProduct).
          if (problem instanceof ApiError && problem.code === "bad_product")
            getJson<Order>(`${API}/${order.id}`).then(onSaved, () => undefined);
        }
        return false;
      }
    });
    saving.current = job;
    return job;
  }, [order.id, wrote, write, onSaved]);

  // Отправка заказа ждёт последнее сохранение.
  const flush = useCallback(
    (): Promise<boolean> => (state === "dirty" ? save() : saving.current),
    [state, save],
  );

  const register = props.registerFlush;
  useEffect(() => register(flush, error), [register, flush, error]);

  // Окно ушло раньше, чем сработала пауза автосохранения (другой раздел, диалог, «Назад»):
  // последняя правка уходит на сервер сразу, а не пропадает.
  const unsaved = useRef<(() => void) | null>(null);
  useEffect(() => {
    unsaved.current = state === "dirty" ? () => void save() : null;
  }, [state, save]);
  useEffect(() => {
    gone.current = false;
    return () => {
      gone.current = true;
      unsaved.current?.();
    };
  }, []);

  useEffect(() => {
    latest.current = { lines, fields };
    if (state !== "dirty" || pause.current === null) return;
    const timer = setTimeout(() => void save(), pause.current);
    return () => clearTimeout(timer);
  }, [lines, fields, state, save]);

  function change(next: DraftLine[]) {
    pause.current = SAVE_MS;
    setLines(next);
    setState("dirty");
  }

  function setField<Key extends keyof DraftFields>(key: Key, value: DraftFields[Key]) {
    pause.current = SAVE_MS;
    setFields((current) => ({ ...current, [key]: value }));
    setState("dirty");
  }

  function patch(index: number, values: Partial<DraftLine>) {
    // Человек ввёл число: строка «Было …» своё сказала.
    const told = "amount" in values ? { was: undefined } : {};
    change(lines.map((row, at) => (at === index ? { ...row, ...values, ...told } : row)));
  }

  // Замена (S35): товар строки меняется, количество в базовой единице остаётся.
  async function replace(index: number, row: OrderSubstitute, quantity: string) {
    setDemandBusy(true);
    setFault(null);
    try {
      const found = await getJson<OrderProduct[]>(`${API}/products`, {
        id: row.product_id,
        price_type_id: fields.price_type_id ?? undefined,
      });
      if (found[0]) change(replaceLine(lines, index, found[0], quantity));
    } catch (problem) {
      setFault({ at: String(lines[index].product_id), text: problemText(problem) });
    }
    setDemandBusy(false);
  }

  // «Сообщить о поступлении»: запись в лист ожидания клиента с количеством строки.
  async function wait(item: OrderLine) {
    setDemandBusy(true);
    setFault(null);
    try {
      const row = await postJson<WaitingItem>("/api/v1/demand/waiting", {
        order_id: order.id,
        product_id: item.product_id,
        quantity: item.quantity,
      });
      setWaiting((rows) => [row, ...rows.filter((other) => other.id !== row.id)]);
      props.onWaits((rows) => [...rows.filter((other) => other.id !== row.id), row]);
    } catch (problem) {
      setFault({ at: String(item.product_id), text: problemText(problem) });
    }
    setDemandBusy(false);
  }

  const waitOf = (id: number | null) =>
    waiting.find((entry) => entry.product_id === id && entry.docs === order.docs);

  function forget(row: WaitingItem) {
    setWaiting((rows) => rows.filter((other) => other.id !== row.id));
    props.onWaits((rows) => rows.filter((other) => other.id !== row.id));
  }

  // Клиент передумал ждать: раньше запись снималась только в день прихода.
  async function unwait(row: WaitingItem) {
    setDemandBusy(true);
    setFault(null);
    try {
      await postJson(`/api/v1/demand/waiting/${row.id}/cancel`);
      forget(row);
    } catch (problem) {
      setFault({ at: String(row.product_id), text: problemText(problem) });
    }
    setDemandBusy(false);
  }

  // Запись товара, от которого клиент отказался. Чужую снимает её менеджер.
  const lostRow = lost ? waitOf(lost.product_id) : undefined;
  const lostWait = lostRow?.can_close === false ? undefined : lostRow;

  const kind = props.setup.price_types.find((row) => row.id === fields.price_type_id);
  // Строка возвращается на своё место. Товар добавили снова — возвращать нечего.
  const moved = movedLines(lines, order.lines_items);
  const back = removed && !lines.some((row) => row.product_id === removed.row.product_id) && (
    <UndoRow
      text={t.undo.line(removed.row.name)}
      busy={false}
      onBack={() => {
        change([...lines.slice(0, removed.index), removed.row, ...lines.slice(removed.index)]);
        setRemoved(null);
      }}
    />
  );
  return (
    <>
      <div className="order-fields">
        <label className="field">
          <span>{o.docs}</span>
          <select value={fields.docs} onChange={(event) => setField("docs", event.target.value)}>
            {Object.entries(t.orderDocs).map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>{o.priceType}</span>
          <select
            value={fields.price_type_id ?? ""}
            onChange={(event) =>
              setField("price_type_id", event.target.value ? Number(event.target.value) : null)
            }
          >
            <option value="">{o.noPriceType}</option>
            <KeptOption
              value={fields.price_type_id}
              among={props.setup.price_types}
              name={props.order.price_type}
            />
            {props.setup.price_types.map((row) => (
              <option key={row.id} value={row.id}>
                {row.name}
              </option>
            ))}
          </select>
          <ForeignTypes rows={props.setup.foreign_types} />
        </label>
        <label className="field">
          <span>{o.deferral}</span>
          <input
            className="num"
            inputMode="numeric"
            value={fields.deferral}
            onChange={(event) => setField("deferral", event.target.value.replace(/\D/g, ""))}
          />
          <small>{o.deferralHint}</small>
        </label>
      </div>

      <ProductSearch
        priceType={kind ? kind.id : null}
        docs={fields.docs}
        onPick={(row) => change(addLine(lines, row))}
      />
      <Companions
        ids={lines.map((line) => line.product_id)}
        onPick={async (id) => {
          try {
            const found = await getJson<OrderProduct[]>(`${API}/products`, {
              id,
              price_type_id: fields.price_type_id ?? undefined,
            });
            if (found[0]) change(addLine(lines, found[0]));
          } catch (problem) {
            setError(problemText(problem));
          }
        }}
      />
      {frequent.length > 0 && (
        <div className="order-frequent">
          <span>{o.frequent}</span>
          {frequent.map((row) => (
            <button
              key={row.product_id}
              type="button"
              className="chip"
              title={o.frequentHint}
              onClick={async () => {
                try {
                  const found = await getJson<OrderProduct[]>(`${API}/products`, {
                    id: row.product_id,
                    price_type_id: fields.price_type_id ?? undefined,
                  });
                  if (found[0]) change(addLine(lines, found[0]));
                } catch (problem) {
                  setError(problemText(problem));
                }
              }}
            >
              <Plus aria-hidden="true" />
              {row.name}
            </button>
          ))}
        </div>
      )}

      <LinesNote count={lines.length} stockAt={order.stock_at} />
      <OnecLate what="stock" />
      {moved.length > 0 && (
        <div className="price-moved" role="status">
          <p>{o.pricesMoved(moved.length)}</p>
          <button
            type="button"
            className="ghost slim"
            onClick={() => {
              fresh.current = true;
              setTaken(moved);
              change([...lines]);
            }}
          >
            {o.pricesTake}
          </button>
          <button
            type="button"
            className="ghost slim"
            onClick={() => change(keepPrices(lines, order.lines_items))}
          >
            {o.pricesKeep}
          </button>
        </div>
      )}
      {taken && moved.length === 0 && (
        <UndoRow
          text={o.pricesTaken(taken.length)}
          busy={false}
          onBack={() => {
            const old = new Map(taken.map((row) => [row.product_id, row.list_price]));
            change(
              lines.map((row) =>
                old.get(row.product_id) && !row.price.trim()
                  ? { ...row, price: plainNumber(old.get(row.product_id)!, false) }
                  : row,
              ),
            );
            setTaken(null);
          }}
        />
      )}
      {lines.length === 0 ? (
        <>
          {back}
          <p className="muted">{o.noLines}</p>
        </>
      ) : (
        <ul className="order-lines" aria-label={o.lines}>
          {lines.map((row, index) => {
            const base = baseQuantity(row);
            const amount = lineAmount(row);
            const item = order.lines_items.find((saved) => saved.product_id === row.product_id);
            const stock = stockText(item, row.unit);
            const asked = waitOf(row.product_id);
            return (
              <Fragment key={row.product_id}>
                {removed?.index === index && back && <li className="order-line-back">{back}</li>}
                <li className="order-line" data-line={row.product_id} tabIndex={-1}>
                  <span className="order-line-name">
                    <b>{row.name}</b>
                    <small className="num">
                      {[row.code, row.pack_label && o.packLabel(row.pack_label)]
                        .filter(Boolean)
                        .join(DOT)}
                    </small>
                    {stock && <small className="order-line-stock num">{stock}</small>}
                    {row.was && (
                      <small className="late-line">
                        {o.wasUnit(formatQty(row.was.quantity, row.was.unit), row.unit)}
                      </small>
                    )}
                    {item?.gone && <GoneProduct />}
                  </span>
                  <span className="order-line-qty">
                    {row.pack_base && (
                      <span className="switch small" role="group">
                        <button
                          type="button"
                          aria-pressed={row.mode === "packs"}
                          onClick={() => patch(index, { mode: "packs" })}
                        >
                          {o.packs}
                        </button>
                        <button
                          type="button"
                          aria-pressed={row.mode === "quantity"}
                          onClick={() => patch(index, { mode: "quantity" })}
                        >
                          {o.unitLabel(row.unit)}
                        </button>
                      </span>
                    )}
                    <span className="stepper">
                      <button
                        type="button"
                        className="icon-button"
                        aria-label={o.less}
                        onClick={() => patch(index, { amount: stepAmount(row.amount, -1) })}
                      >
                        <Minus aria-hidden="true" />
                      </button>
                      <input
                        className="num"
                        inputMode="decimal"
                        aria-label={o.quantityLabel(row.name)}
                        value={row.amount}
                        onChange={(event) => patch(index, { amount: event.target.value })}
                      />
                      <button
                        type="button"
                        className="icon-button"
                        aria-label={o.more}
                        onClick={() => patch(index, { amount: stepAmount(row.amount, 1) })}
                      >
                        <Plus aria-hidden="true" />
                      </button>
                    </span>
                    <small className="num">
                      {row.mode === "packs" && base
                        ? o.equals(plainNumber(base), row.unit)
                        : row.mode === "quantity"
                          ? o.unitLabel(row.unit)
                          : ""}
                    </small>
                  </span>
                  <span className="order-line-price" data-title={o.price}>
                    <MoneyInput
                      aria-label={o.priceLabel(row.name)}
                      placeholder={row.list_price ? formatMoney(row.list_price) : "—"}
                      value={row.price}
                      onChange={(price) => patch(index, { price })}
                    />
                    <small>
                      {isManual(row) ? (
                        <span className="badge status-refused">{o.manual}</span>
                      ) : row.list_price ? (
                        [
                          o.listPrice(
                            row.pack_base
                              ? o.pricePer(money(row.list_price), row.unit)
                              : money(row.list_price),
                          ),
                          item?.price_now && o.priceNow(money(item.price_now)),
                        ]
                          .filter(Boolean)
                          .join(", ")
                      ) : fields.price_type_id === null ? (
                        o.pickPriceType
                      ) : (
                        o.noListPrice
                      )}
                    </small>
                  </span>
                  <b className="num order-line-amount" data-title={o.columns.total}>
                    {money(amount)}
                  </b>
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={o.remove(row.name)}
                    title={o.remove(row.name)}
                    onClick={() => {
                      change(lines.filter((_, at) => at !== index));
                      setRemoved({ row, index });
                    }}
                  >
                    <X aria-hidden="true" />
                  </button>
                  {item && isShort(item) && (
                    <LineDemand
                      item={item}
                      waiting={asked}
                      busy={demandBusy}
                      onReplace={(swap) =>
                        void replace(index, swap, baseQuantity(row) ?? item.quantity)
                      }
                      onWait={() => void wait(item)}
                      onUnwait={(row) => void unwait(row)}
                      onLost={() => setLost(item)}
                      refused={<FaultLine fault={fault} at={String(item.product_id)} />}
                    />
                  )}
                </li>
              </Fragment>
            );
          })}
          {removed && removed.index >= lines.length && back && (
            <li className="order-line-back">{back}</li>
          )}
        </ul>
      )}
      {lost && (
        <LostWindow
          orderId={order.id}
          item={lost}
          wait={lostWait}
          onClose={() => setLost(null)}
          onDone={(over) => {
            change(lines.filter((line) => line.product_id !== lost.product_id));
            if (over && lostWait) forget(lostWait);
            setLost(null);
          }}
        />
      )}
      <p className="order-total">
        <span>{o.total}</span>
        <b className="num">{money(orderSum(lines))}</b>
      </p>
      <label className="field">
        <span>{o.note}</span>
        <LongText
          rows={2}
          limit={500}
          value={fields.note}
          onChange={(event) => setField("note", event.target.value)}
        />
      </label>
      <p className="save-state" role="status">
        {state === "saving" ? o.saving : state === "saved" ? o.saved : ""}
      </p>
    </>
  );
}

// Над строками: сколько товаров в длинном заказе и на какой час остаток.
function LinesNote({ count, stockAt }: { count: number; stockAt: string | null }) {
  const text = [
    count > MANY_LINES ? o.linesCount(count) : "",
    stockAt ? o.stockAt(formatMoment(stockAt)) : "",
  ].filter(Boolean);
  return text.length > 0 ? <p className="muted num">{text.join(DOT)}</p> : null;
}

function Lines(props: {
  order: Order;
  // Строки, отметка которых ждёт связи (T62).
  waiting: Set<number | undefined>;
  // Склад отмечает строку: товара нет / товар есть.
  onMissing?: (line: OrderLine) => void;
  onFound?: (line: OrderLine) => void;
  refused: (line: OrderLine) => ReactNode;
  // Кто ведёт заказ: отгрузить меньше (D-304).
  onReduce?: (line: OrderLine) => void;
}) {
  const { order } = props;
  const prices = order.total !== null;
  const supply = supplyOf(order.lines_items, props.waiting);
  return (
    <section className="card-part">
      <h3>{o.lines}</h3>
      <LinesNote
        count={order.lines_items.length}
        // У отгруженного заказа остатка в строках нет: и час остатка ни к чему (круг 98).
        stockAt={order.lines_items.some((row) => stockText(row, row.unit)) ? order.stock_at : null}
      />
      {/* Склад видит товар сам: строка нужна тому, кто решает по числу в CRM. */}
      {prices && ["check", "reserve"].includes(order.stage) && <OnecLate what="stock" />}
      {/* Вместо «Собран» и «Отгружено»: почему этих кнопок сейчас нет (T62, круг 45). */}
      {props.onReduce && supply === "wait" ? (
        <p className="late-line order-stuck">{o.supplyMine}</p>
      ) : (
        props.onMissing && supply && <p className="muted">{o.supplyHint[supply]}</p>
      )}
      <ul className="order-lines read">
        {order.lines_items.map((row) => (
          <li
            key={row.id}
            // Товар уже пришёл в 1С: красная «нет на складе» спорила со строкой «Пришло» (T62).
            className={row.missing && !row.purchase_received ? "order-line missing" : "order-line"}
            data-line={row.product_id}
            tabIndex={-1}
          >
            <span className="order-line-name">
              <b>{row.name}</b>
              <small className="num">{row.code}</small>
              {stockText(row, row.unit) && (
                <small className="order-line-stock num">{stockText(row, row.unit)}</small>
              )}
              {row.missing && (
                <span className="order-line-missing">
                  <span
                    className={`badge ${row.purchase_received ? "status-active" : "status-refused"}`}
                  >
                    {row.purchase_received ? o.missingCame : o.missingMark}
                  </span>
                  {row.missing_note && <small>{row.missing_note}</small>}
                  <small>
                    {props.waiting.has(row.id)
                      ? box.pendingHere
                      : row.purchase_received
                        ? o.purchaseReceived(
                            formatDate(row.purchase_received.day),
                            row.purchase_received.number,
                          )
                        : row.purchase_ordered_at
                          ? o.purchaseOrdered(
                              formatMoment(row.purchase_ordered_at),
                              row.purchase_ordered_by,
                              row.purchase_note,
                            )
                          : o.purchaseWaiting}
                  </small>
                </span>
              )}
            </span>
            <span className="num order-line-qty">
              {row.packs !== null
                ? o.packsLine(
                    plainNumber(row.packs),
                    row.pack_label,
                    plainNumber(row.quantity),
                    row.unit,
                  )
                : o.baseLine(plainNumber(row.quantity), row.unit)}
              {row.unit_now && <small className="late-line">{o.unitNow(row.unit_now)}</small>}
            </span>
            {prices && (
              <span
                className={row.price === null ? "order-line-price none" : "num order-line-price"}
              >
                {row.price === null
                  ? o.linePriceNone
                  : row.packs === null
                    ? money(row.price)
                    : o.pricePer(money(row.price), row.unit)}
                {row.manual && <span className="badge status-refused">{o.manual}</span>}
                {row.price_now && <small>{o.priceNow(money(row.price_now))}</small>}
              </span>
            )}
            {prices && (
              <b className="num order-line-amount">{row.price !== null && money(row.amount)}</b>
            )}
            {(props.onReduce || props.onMissing) && (
              <span className="order-line-steps">
                {props.onReduce && (
                  <button className="link" type="button" onClick={() => props.onReduce?.(row)}>
                    {row.missing ? o.actions.reduceMissing : o.actions.reduce}
                  </button>
                )}
                {props.onMissing && !row.missing && (
                  <button className="link" type="button" onClick={() => props.onMissing?.(row)}>
                    {o.actions.markMissing}
                  </button>
                )}
                {props.onFound && row.missing && (
                  <button className="link" type="button" onClick={() => props.onFound?.(row)}>
                    {o.actions.found}
                  </button>
                )}
              </span>
            )}
            {props.refused(row)}
          </li>
        ))}
      </ul>
      {prices && (
        <p className="order-total">
          <span>{o.total}</span>
          <b className="num">{money(order.total)}</b>
        </p>
      )}
    </section>
  );
}

type Dialog =
  | "decide"
  | "cancel"
  | "ask_cancel"
  | "upload"
  | "send"
  | "quality"
  | "ship"
  | "shipping"
  | "pay"
  | "missing"
  | "reduce"
  | "bill_buyer"
  | "sale_buyer"
  | "buyer"
  | null;

// Строка действий заказа (T62).
function OrderActions(props: {
  order: Order;
  busy: boolean;
  fault: string;
  onRun: (path: string, body?: object) => Promise<void>;
  onDialog: (kind: Dialog) => void;
  onSubmit: () => Promise<void>;
  onRepeat: () => Promise<void>;
  // Товар у клиента: на него жалуются. Нет права принимать претензии — нет и пункта.
  onClaim?: () => void;
}) {
  const { order } = props;
  const ask = async (step: keyof typeof o.asks, path: string) => {
    if (await askFirst(o.asks[step])) void props.onRun(path);
  };
  // Действия роли по порядку важности. Главное — шаг этапа, остальные стоят рядом или в меню.
  const every: (Action & { key: string })[] = [
    { key: "submit", label: o.actions.submit, icon: Send, onPick: () => void props.onSubmit() },
    {
      key: "approve",
      label: o.decideTitle,
      icon: ClipboardCheck,
      onPick: () => props.onDialog("decide"),
    },
    {
      key: "upload",
      label: o.actions.upload,
      icon: FileUp,
      onPick: () => props.onDialog("upload"),
    },
    {
      key: "onec_bill",
      label: o.actions.onec_bill,
      icon: ReceiptText,
      hint: o.actionHints.onec_bill,
      // Проводок у счёта нет, клиенту он сам не уходит: спрашивать не о чем (T88).
      onPick: () =>
        needsBuyer(order) ? props.onDialog("bill_buyer") : void props.onRun("/onec-bill"),
    },
    {
      key: "onec_sale",
      label: o.actions.onec_sale,
      icon: FileOutput,
      hint: o.actionHints.onec_sale,
      onPick: () =>
        needsBuyer(order) ? props.onDialog("sale_buyer") : void ask("onec_sale", "/onec-sale"),
    },
    {
      key: "deliver",
      label: o.actions.send,
      icon: Send,
      onPick: () => props.onDialog("send"),
    },
    {
      key: "handed",
      label: o.actions.handed,
      icon: Check,
      hint: o.actionHints.handed,
      onPick: () => ask("handed", "/handed"),
    },
    {
      key: "pay",
      label: o.actions.pay,
      icon: Wallet,
      hint: o.actionHints.pay,
      onPick: () => props.onDialog("pay"),
    },
    {
      key: "pack",
      label: o.actions.pack,
      icon: PackageCheck,
      hint: o.actionHints.pack,
      // Состав мог смениться, пока он собирал или ждал связи: отметка помнит, какой он видел (D-307).
      onPick: () => void props.onRun("/packed", { packed: true, seen: order.changed_at ?? "none" }),
    },
    {
      key: "apart",
      label: o.actions.apart,
      icon: PackageOpen,
      hint: o.actionHints.apart,
      onPick: () => void props.onRun("/apart", { done: true }),
    },
    {
      key: "apart_back",
      label: o.actions.apart_back,
      icon: RotateCcw,
      onPick: () => void props.onRun("/apart", { done: false }),
    },
    {
      key: "ship",
      label: o.actions.ship,
      icon: Truck,
      hint: o.actionHints.ship,
      onPick: () => props.onDialog("ship"),
    },
    {
      key: "unpack",
      label: o.actions.unpack,
      icon: RotateCcw,
      hint: o.actionHints.unpack,
      onPick: () => void props.onRun("/packed", { packed: false }),
    },
    {
      key: "picking",
      label: o.actions.picking,
      icon: FileText,
      href: `${API}/${order.id}/picking`,
      file: ".pdf",
    },
    {
      key: "send",
      label: o.copy,
      icon: FileText,
      href: `${API}/${order.id}/copy`,
      file: ".pdf",
    },
    {
      key: "extend",
      label: o.actions.extend,
      icon: Timer,
      onPick: () => void props.onRun("/reserve"),
    },
    {
      key: "draft",
      label: o.actions.draft,
      icon: RotateCcw,
      // До резерва терять нечего: заказ возвращается без вопроса.
      onPick: () =>
        order.stage === "reserve"
          ? ask(hasPapers(order) ? "draftDocs" : "draft", "/draft")
          : void props.onRun("/draft"),
    },
    { key: "repeat", label: o.actions.repeat, icon: Copy, onPick: () => void props.onRepeat() },
    {
      key: "cancel",
      label: o.actions.cancel,
      icon: Ban,
      danger: true,
      onPick: () => props.onDialog("cancel"),
    },
    {
      // Оплаченный заказ отменяется после возврата денег: сначала просьба (D-305).
      key: "ask_cancel",
      label: o.actions.ask_cancel,
      icon: Ban,
      danger: true,
      onPick: () => props.onDialog("ask_cancel"),
    },
    {
      key: "keep",
      label: o.actions.keep,
      icon: RotateCcw,
      hint: o.actionHints.keep,
      onPick: () => void props.onRun("/ask-cancel", { asked: false }),
    },
    {
      key: "unpay",
      label: order.refund_asked ? o.actions.unpayBack : o.actions.unpay,
      icon: order.refund_asked ? Check : Wallet,
      hint: o.actionHints.unpay,
      onPick: () => ask(order.refund_asked ? "unpayBack" : "unpay", "/unpaid"),
    },
  ];
  const allowed = windowActions(order);
  // «Продлить резерв» уже стоит в записи о снятом резерве (D-306).
  const shown = holdNote(order) ? allowed.filter((key) => key !== "extend") : allowed;
  const actions = every.filter((item) => shown.includes(item.key));
  if (props.onClaim) {
    actions.push({
      key: "claim",
      label: t.claims.add,
      icon: Plus,
      onPick: props.onClaim,
    });
  }
  // Товар уже у клиента: лист сборки больше не первый в ряду.
  if (order.shipped_at) actions.sort((a, b) => +(a.key === "picking") - +(b.key === "picking"));
  // Товара не хватает, и решает это сам читатель: сначала строка, потом документы и отправка (D-304).
  const stuck = allowed.includes("reduce") && supplyOf(order.lines_items, new Set()) === "wait";
  // Счёт создаёт 1С: до оплаты по нему главного шага нет, накладная стоит в меню.
  const waits = order.deferral_days === 0 && billOnTheWay(order);
  const next = stuck || waits ? null : mainAction(order.stage, allowed, order.deferral_days > 0);
  const first = order.refund_asked ? "unpay" : next;
  const main = actions.find((item) => item.key === first);
  const rest = actions.filter((item) => item !== main);
  return <ActionBar main={main} items={rest} busy={props.busy} fault={props.fault} />;
}

// Как часто открытый заказ спрашивает о накладной из 1С и об отправке файла.
const WORK_EVERY = 15_000;

// Окно заказа: черновик для правки или карточка заказа с действиями роли.
export default function OrderWindow(props: {
  me: Me;
  orderId: number;
  onClose: () => void;
  onOpen?: (orderId: number) => void;
}) {
  const [order, setOrder] = useState<Order | null>(null);
  useGuide("order", order !== null);
  const [setup, setSetup] = useState<OrdersSetup | null>(null);
  // Ошибка помнит место своей кнопки: внизу окна полоса с ошибкой росла и закрывала кнопку, которую
  // надо нажать ещё раз (T62, круг 110). Без места ошибка стоит в полосе действий.
  const [{ error, at: place }, setFailed] = useState({ error: "", at: "" });
  const setError = useCallback((text: string, at = "") => setFailed({ error: text, at }), []);
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<Dialog>(null);
  // Строка окна «Товара нет» или «Уменьшить».
  const [pickedLine, setPickedLine] = useState<OrderLine | null>(null);
  const [notice, setNotice] = useState("");
  // Окно претензии поверх заказа: новая или уже принятая.
  const [claimOpen, setClaimOpen] = useState<number | "new" | null>(null);
  const [claimTurn, setClaimTurn] = useState(0);
  const flushRef = useRef<() => Promise<boolean>>(async () => true);
  // Правка черновика не сохранилась. Полоса действий всегда на экране: отказ виден и у «+»
  // первой строки, и у «Отправить заказ» (T62, круг 44).
  const [unsaved, setUnsaved] = useState("");
  const registerFlush = useCallback((flush: () => Promise<boolean>, failed: string) => {
    flushRef.current = flush;
    setUnsaved(failed);
  }, []);
  // Закрытие ждёт последнее сохранение. Ошибку человек уже видел — окно закрывается сразу.
  const beforeClose = async () => unsaved !== "" || flushRef.current();
  const onSaved = useCallback(
    (saved: Order) => {
      setOrder(saved);
      setError("");
    },
    [setError],
  );
  const onWaits = useCallback(
    (change: (rows: ClientWait[]) => ClientWait[]) =>
      setOrder((now) => now && { ...now, waits: change(now.waits ?? []) }),
    [],
  );
  // Время правки заказа, который видит человек: с ним уходят запись и отправка (D-236).
  const seenRef = useRef("");
  const [take, setTake] = useState(0);
  // Свежий заказ с сервера целиком: черновик начинается с него заново.
  const adopt = useCallback((fresh: Order) => {
    seenRef.current = fresh.updated_at;
    setOrder(fresh);
    setTake((value) => value + 1);
  }, []);
  const onChanged = useCallback(
    (fresh: Order, why: string) => {
      adopt(fresh);
      setDialog(null);
      setError(why);
    },
    [setError, adopt],
  );
  // Отметки склада этого заказа, которые ждут связи (S64).
  const [pending, setPending] = useState<Mark[]>([]);
  const [reload, setReload] = useState(0);
  const waited = useRef(0);

  useEffect(() => {
    const store = storage();
    if (!store) return;
    const update = () => {
      const marks = pendingFor(readBox(store), props.orderId, props.me.id);
      // Очередь заказа ушла на сервер: окно читает заказ заново.
      if (waited.current > 0 && marks.length === 0) {
        setNotice("");
        setReload((value) => value + 1);
      }
      waited.current = marks.length;
      setPending(marks);
    };
    update();
    window.addEventListener(OUTBOX_EVENT, update);
    window.addEventListener("storage", update);
    return () => {
      window.removeEventListener(OUTBOX_EVENT, update);
      window.removeEventListener("storage", update);
    };
  }, [props.orderId, props.me.id]);

  useEffect(() => {
    let active = true;
    Promise.all([loadOrdersSetup(), getJson<Order>(`${API}/${props.orderId}`)])
      .then(([options, data]) => {
        if (!active) return;
        setSetup(options);
        adopt(data);
        setError("");
        if (data.skipped) setNotice(o.skipped(data.skipped));
      })
      .catch((problem) => {
        if (!active) return;
        setError(cardFault(problem, o.notYours));
      });
    return () => {
      active = false;
    };
  }, [props.orderId, reload, again, adopt, setError]);
  // Черновик человек правит: ему меняем проверку и имя, строки остаются его.
  useCardClosed(() => {
    getJson<Order>(`${API}/${props.orderId}`)
      .then((fresh) =>
        order?.stage === "draft" && fresh.stage === "draft" ? setOrder(fresh) : adopt(fresh),
      )
      .catch(() => undefined);
  });

  // Нажали «Создать накладную в 1С» и ждут её с открытым заказом: строка «до 5 минут» стояла, а
  // готовая накладная не появлялась, пока заказ не откроют заново. Так же стояло «в очереди» у
  // файла, который уже ушёл клиенту или не ушёл (T62, круг 102).
  // Открыто окно действия или действие идёт — заказ под рукой не меняется, и начатый ответ не нужен.
  const free = !busy && dialog === null && claimOpen === null;
  const waiting = free && order !== null && awaitsWork(order);
  useEffect(() => {
    if (!waiting) return;
    let active = true;
    const timer = window.setInterval(() => {
      if (document.hidden || !navigator.onLine) return;
      getJson<Order>(`${API}/${props.orderId}`)
        .then((fresh) => active && adopt(fresh))
        .catch(() => undefined); // нет связи — стоит последнее, скажет кнопка
    }, WORK_EVERY);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [waiting, props.orderId, adopt]);

  async function run(path: string, body: object = {}, at = "") {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const at = path === "/submit" ? seenRef.current : undefined;
      adopt(await postJson<Order>(`${API}/${props.orderId}${path}`, body, at));
      setDialog(null);
    } catch (problem) {
      const store = storage();
      // Нет связи на складе: «Собран» и «Товара нет» ждут связи в очереди браузера (S64).
      const mark = { path: path as MarkPath, body: body as MarkBody };
      const offline = order && store && isNoLink(problem) && QUEUED.includes(path);
      const label = offline ? markLabel(order, mark.path, mark.body) : "";
      if (offline && keep(store, { order: props.orderId, ...mark, label, who: props.me.id })) {
        setDialog(null);
        setNotice(box.queued);
      } else {
        const read = () => getJson<Order>(`${API}/${props.orderId}`);
        // Черновик изменили в другом окне: отправку человек решает по свежему составу.
        const recut = problem instanceof ApiError && problem.code === "lines_changed";
        const barred = problem instanceof ApiError && problem.code === "order_blocked";
        const changed = recut || isChanged(problem) ? await read().catch(() => null) : null;
        const fresh = changed ?? (await afterMove(problem, read));
        if (changed) onChanged(changed, recut ? t.errors.lines_changed : o.changedElsewhere);
        else if (fresh) onChanged(fresh, t.stepGone);
        else if (barred) {
          // Запрет мог появиться, пока человек собирал заказ: причину берём из свежей проверки.
          const now = await read().catch(() => order);
          if (now) adopt(now);
          setError(blockText(now?.checks ?? []));
        } else setError(problemText(problem), at);
      }
    } finally {
      setBusy(false);
    }
  }

  // Ответ о документе о качестве менеджер увидел: дело уходит с его экрана дня (D-310). Отметка не
  // записалась — дело осталось, и это не повод пугать человека.
  const answered = order?.quality?.fresh ?? false;
  useEffect(() => {
    if (answered) postJson(`${API}/${props.orderId}/quality/seen`).catch(() => undefined);
  }, [answered, props.orderId]);

  // Просьба о документе в черновике: сначала уходит набранное, ответ сервера — заказ целиком.
  async function runSaved(path: string, body?: object, at?: string) {
    setBusy(true);
    const saved = await flushRef.current();
    setBusy(false);
    if (saved) await run(path, body, at);
  }

  // Новое действие начинается с чистого листа: ошибка прошлого к нему не относится.
  function ask(next: Dialog) {
    setError("");
    setDialog(next);
  }

  async function submit() {
    setBusy(true);
    const saved = await flushRef.current();
    setBusy(false);
    if (saved) await run("/submit");
  }

  // Ответ на «Отгрузку» — заказ целиком: сначала уходит набранное в черновике.
  async function editShipping() {
    setBusy(true);
    const saved = await flushRef.current();
    setBusy(false);
    if (saved) ask("shipping");
  }

  async function repeat() {
    if (!order) return;
    setBusy(true);
    try {
      const made = await postJson<Order>(API, {
        client_id: order.client_id,
        repeat_of: order.id,
      });
      props.onOpen?.(made.id);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const refused = (at: string) => (place === at && error ? <ErrorLine text={error} acted /> : null);

  const title = order
    ? `${o.title(order.id)}\u00a0· ${nameText(order.client_name)}`
    : o.title(props.orderId);
  const can = (action: string) => order?.actions.includes(action) ?? false;
  const claims = Boolean(order?.shipped_at) && props.me.menu.includes("claims");
  const closeClaim = () => {
    setClaimOpen(null);
    setClaimTurn((value) => value + 1);
  };
  const marked = order && withMarks(order, pending);
  return (
    <Modal
      title={title}
      card={{ kind: "order", id: props.orderId }}
      onClose={props.onClose}
      beforeClose={beforeClose}
      wide
      xl
      sticky
    >
      {!order && <Reading error={error} onRetry={retry} />}
      {order && marked && setup && (
        <>
          <div className="order-layout">
            <aside className="order-props" aria-label={o.props.title}>
              <h3>{o.props.title}</h3>
              <dl className="props">
                <div>
                  <dt>{o.props.stage}</dt>
                  <dd>
                    <span className={`badge stage-${order.stage}`}>
                      {t.orderStages[order.stage]}
                    </span>
                  </dd>
                </div>
                <div>
                  <dt>{o.props.client}</dt>
                  <dd>
                    <ClientName id={order.client_id} name={order.client_name} />
                    {canWrite(props.me) && <WriteButton clientId={order.client_id} />}
                  </dd>
                </div>
                <div>
                  <dt>{o.props.docs}</dt>
                  <dd>{t.orderDocs[order.docs]}</dd>
                </div>
                <div>
                  <dt>{o.props.payment}</dt>
                  <dd>{o.payment(order.deferral_days)}</dd>
                </div>
                {order.price_type && (
                  <div>
                    <dt>{o.props.priceType}</dt>
                    <dd>{order.price_type}</dd>
                  </div>
                )}
                {order.owner && (
                  <div>
                    <dt>{o.props.owner}</dt>
                    <dd>{order.owner}</dd>
                  </div>
                )}
                {/* «Итого» длинного заказа внизу: на компьютере сумма стоит и в панели. */}
                {order.total !== null && order.lines_items.length > MANY_LINES && (
                  <div className="wide-only">
                    <dt>{o.columns.total}</dt>
                    <dd className="num">{money(order.total)}</dd>
                  </div>
                )}
                {order.repeat_of && (
                  <div>
                    <dt>{o.props.repeat}</dt>
                    <dd>{o.title(order.repeat_of)}</dd>
                  </div>
                )}
              </dl>
              <Facts order={order} />
              <Files
                order={order}
                canSend={can("send")}
                onSend={() => ask("send")}
                onBuyer={() => ask("buyer")}
              />
              <OrderQuality
                order={order}
                busy={busy}
                canWork={can("send")}
                onRun={(path, body) => void runSaved(path, body, "quality")}
                refused={refused("quality")}
                onSend={() => ask("quality")}
              />
            </aside>
            <div className="order-work">
              <Steps order={order} />
              {payLate(order) && canWrite(props.me) && (
                <WriteButton
                  clientId={order.client_id}
                  label={o.payRemind}
                  text={payDraft(order)}
                />
              )}
              {notice && <p className="muted">{notice}</p>}
              {pending.length > 0 && (
                <p className="order-note outbox-here" role="status">
                  <CloudOff aria-hidden="true" />
                  <b>{box.pendingHere}:</b> {pending.map((mark) => mark.label).join("; ")}
                </p>
              )}
              {order.approval_note && (
                <p className="order-note" role="note">
                  <b>{o.approvalNote}:</b> {order.approval_note}
                </p>
              )}
              {order.refund_asked && (
                <p className="order-note lines" role="status">
                  <b>{can("unpay") ? o.refund.mine : o.refund.waits}</b>
                  {"\n"}
                  {o.refund.why(
                    t.orderCancel[order.cancel_reason] ?? order.cancel_reason,
                    order.cancel_note,
                  )}
                </p>
              )}
              {/* Документы склад не делает: ему говорит запись о коробке. */}
              {order.total !== null && <Changed order={order} />}
              {props.me.actions.includes("orders.ship") && <BoxNote order={marked} />}
              {holdNote(order) && (
                <div className="order-note" role="status">
                  <p>
                    <b>{holdNote(order)}</b>
                  </p>
                  {refused("hold")}
                  <button
                    className="ghost compact"
                    type="button"
                    disabled={busy}
                    onClick={() => void run("/reserve", {}, "hold")}
                  >
                    {o.actions.extend}
                  </button>
                </div>
              )}
              <ShipLine
                order={order}
                onEdit={can("shipping") ? () => void editShipping() : undefined}
              />
              {/* Заметка менеджера стоит до товаров: склад читает её раньше сборки (T62). */}
              {order.note && order.stage !== "draft" && (
                <p className="order-note lines" role="note">
                  <b>{o.note}:</b> {order.note}
                </p>
              )}
              {can("edit") ? (
                <DraftEditor
                  key={`${order.id}|${take}`}
                  order={order}
                  setup={setup}
                  seenRef={seenRef}
                  onSaved={onSaved}
                  onChanged={onChanged}
                  onWaits={onWaits}
                  registerFlush={registerFlush}
                />
              ) : (
                <Lines
                  order={marked}
                  waiting={new Set(pending.map((mark) => mark.body.line_id))}
                  onMissing={
                    can("missing")
                      ? (line) => {
                          setPickedLine(line);
                          ask("missing");
                        }
                      : undefined
                  }
                  onReduce={
                    can("reduce")
                      ? (line) => {
                          setPickedLine(line);
                          ask("reduce");
                        }
                      : undefined
                  }
                  onFound={
                    can("missing")
                      ? (line) =>
                          void run(
                            "/missing",
                            { line_id: line.id, missing: false },
                            `line${line.id}`,
                          )
                      : undefined
                  }
                  refused={(line) => refused(`line${line.id}`)}
                />
              )}
              {claims && <OrderClaims order={order} turn={claimTurn} onOpen={setClaimOpen} />}
              {order.stage !== "cancelled" && order.total !== null && <Checks order={order} />}
              <details className="card-part">
                <summary>{o.history}</summary>
                <ul className="events">
                  {order.history.map((row, index) => (
                    <li key={`${row.at}-${index}`}>
                      <span className="num">
                        {o.event(
                          t.orderEvents[row.action] ?? row.action,
                          row.times ?? 1,
                          Number(row.total) > 0 ? money(row.total ?? "") : "",
                        )}
                        {row.cut && `${DOT}${cutText(row.cut)}`}
                      </span>
                      <small>
                        {row.actor}
                        {DOT}
                        {formatMoment(row.at)}
                      </small>
                    </li>
                  ))}
                </ul>
              </details>
            </div>
          </div>
          <OrderActions
            order={marked}
            busy={busy}
            // Ошибка окна действия видна в нём самом, а не под затемнением (T62).
            fault={(!dialog && !place && error) || (can("edit") ? unsaved : "")}
            onRun={run}
            onDialog={ask}
            onSubmit={submit}
            onRepeat={repeat}
            onClaim={
              claims && props.me.actions.includes("claims.create")
                ? () => setClaimOpen("new")
                : undefined
            }
          />
          {claimOpen === "new" && (
            <ClaimStart
              me={props.me}
              client={{ id: order.client_id, name: order.client_name }}
              orderId={order.id}
              onClose={closeClaim}
            />
          )}
          {typeof claimOpen === "number" && (
            <ClaimWindow me={props.me} claimId={claimOpen} onClose={closeClaim} />
          )}
          {dialog && (
            <ActionWindow
              kind={dialog}
              order={order}
              line={pickedLine}
              busy={busy}
              error={error}
              payInfo={props.me.actions.includes("payments.check")}
              canTerms={props.me.actions.includes("orders.terms")}
              onClose={() => ask(null)}
              onRun={run}
              onUpload={async (file, kind) => {
                setBusy(true);
                setError("");
                try {
                  setOrder(
                    await upload<Order>(`${API}/${order.id}/files`, file, {
                      kind,
                    }),
                  );
                  setDialog(null);
                } catch (problem) {
                  setError(problemText(problem));
                } finally {
                  setBusy(false);
                }
              }}
            />
          )}
        </>
      )}
    </Modal>
  );
}

// «Соль: было 100 кг, стало 60 кг».
function cutText(cut: NonNullable<OrderEvent["cut"]>): string {
  const was = formatQty(cut.was, cut.unit);
  if (Number(cut.now) === 0) return o.changed.gone(cut.product, was);
  return o.changed.cut(cut.product, was, formatQty(cut.now, cut.unit));
}

// Почему заказ снова ждёт документы (D-304): бухгалтер видел «Нужен документ 1С» у заказа, где
// счёт и накладная уже лежат.
function Changed({ order }: { order: Order }) {
  const cuts = order.stage === "cancelled" ? null : cutsOf(order);
  if (!cuts) return null;
  return (
    <div className="order-note" role="status">
      <b>{o.changed.title}</b>
      {cuts.map((row) => (
        <p key={row.at}>
          {row.cut ? cutText(row.cut) : o.changed.buyer}
          <small className="muted">
            {row.actor}
            {DOT}
            {formatMoment(row.at)}
          </small>
        </p>
      ))}
    </div>
  );
}

// Кладовщику: коробка собрана на прежний состав, что из неё выложить и что доложить (D-307).
function BoxNote({ order }: { order: Order }) {
  const note = boxNote(order);
  if (!note) return null;
  return (
    <div className="order-note" role="status">
      <b>{note.title}</b>
      {note.moves.map((text) => (
        <p key={text}>{text}</p>
      ))}
    </div>
  );
}

function Facts({ order }: { order: Order }) {
  const rows: string[] = [];
  if (order.reserved_until) rows.push(o.reserveTill(formatMoment(order.reserved_until)));
  if (order.reserve_released) rows.push(o.reserveReleased);
  if (order.approved_by && order.approved_at)
    rows.push(o.approvedBy(order.approved_by, formatMoment(order.approved_at)));
  if (order.paid_at) rows.push(o.paidBy(order.paid_by, formatMoment(order.paid_at)));
  if (order.packed_at && !order.shipped_at)
    rows.push(o.packedBy(order.packed_by, formatMoment(order.packed_at)));
  if (order.shipped_at) rows.push(o.shippedBy(order.shipped_by, formatMoment(order.shipped_at)));
  if (order.due_on && !order.paid_at) rows.push(o.dueOn(formatDate(order.due_on)));
  if (order.ship_note) rows.push(`${o.shipNote}: ${order.ship_note}`);
  if (rows.length === 0) return null;
  return (
    <ul className="order-facts">
      {rows.map((row) => (
        <li key={row}>{row}</li>
      ))}
    </ul>
  );
}

// Претензии по этому заказу: претензия знала свой заказ, а заказ о ней молчал (T62, круг 74).
function OrderClaims(props: { order: Order; turn: number; onOpen: (id: number) => void }) {
  const { id, client_id: client } = props.order;
  const [rows, setRows] = useState<Claim[]>([]);
  useEffect(() => {
    let active = true;
    getJson<ClaimPage>("/api/v1/claims", { client_id: client, view: "all" })
      .then((page) => active && setRows(page.items.filter((row) => row.order_id === id)))
      // Подсказка у заказа: её ошибка не закрывает заказ, раздел «Претензии» скажет сам.
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [id, client, props.turn]);
  if (rows.length === 0) return null;
  return (
    <section className="card-part">
      <h3>{t.claims.inCard}</h3>
      <ul className="merges">
        {rows.map((row) => (
          <li key={row.id}>
            <span>
              <b>{t.claims.title(row.id)}</b>
              <small>
                {[row.decision && t.claims.decisions[row.decision], t.claims.status[row.status]]
                  .filter(Boolean)
                  .join(DOT)}
              </small>
            </span>
            <button className="link" type="button" onClick={() => props.onOpen(row.id)}>
              {t.open}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Files(props: { order: Order; canSend: boolean; onSend: () => void; onBuyer: () => void }) {
  const { order } = props;
  // В черновик файлы ещё рано класть, в отменённый заказ — уже незачем.
  const idle = order.stage === "draft" || order.stage === "cancelled";
  const sale = order.onec_sale ?? order.onec_sale_second;
  const bill = onecBillText(order);
  if (idle && order.files.length === 0 && !sale) return null;
  return (
    <section className="card-part">
      <h3>{o.files}</h3>
      <BuyerLine order={order} onPick={props.onBuyer} />
      {bill && order.onec_bill && (
        <OnecLine paper={order.onec_bill} text={bill} what="bill" note={order.onec_bill.old} />
      )}
      {order.onec_sale && <OnecSaleLine sale={order.onec_sale} what="waybill" />}
      {order.onec_sale_second && (
        <OnecSaleLine sale={order.onec_sale_second} what="waybill_second" />
      )}
      {order.files.length === 0 ? (
        <p className="muted">{order.total === null ? o.noWaybill : o.noFiles}</p>
      ) : (
        <ul className="merges">
          {order.files.map((item) => (
            <li key={item.id}>
              <span>
                <b>{fileTitle(item)}</b>
                {item.outdated && <small className="late-line">{o.fileOld}</small>}
                <small>
                  {[
                    o.fileLine(item.added_by, formatMoment(item.added_at)),
                    item.sent_at ? o.fileSent(item.sent_by, formatMoment(item.sent_at)) : "",
                    item.state ? (t.priceStates[item.state] ?? item.state) : "",
                  ]
                    .filter(Boolean)
                    .join(DOT)}
                </small>
              </span>
              <a className="link" {...fileLook(`${API}/${order.id}/files/${item.id}`, item.name)}>
                {opensInTab(item.name) ? t.open : o.download}
              </a>
            </li>
          ))}
        </ul>
      )}
      {props.canSend && (
        <button className="link with-icon" type="button" onClick={props.onSend}>
          <Send aria-hidden="true" />
          {o.actions.send}
        </button>
      )}
    </section>
  );
}

function OnecSaleLine({ sale, what }: { sale: OnecSale; what: "waybill" | "waybill_second" }) {
  const note = sale.old || sale.left;
  return <OnecLine paper={sale} text={onecSaleText(sale)} what={what} note={note} />;
}

// Документ, который создаёт 1С: накладная или счёт. note — человеку есть что сделать.
function OnecLine(props: {
  paper: OnecSale;
  text: string;
  what: "waybill" | "waybill_second" | "bill";
  note?: boolean;
}) {
  const { status, error_text } = props.paper;
  const line = (
    <p className={status === "failed" || props.note ? "order-note" : "muted"} role="status">
      {props.text}
      {status === "failed" && error_text && <small> {error_text}</small>}
    </p>
  );
  // «Ждёт обмена, до 5 минут» — неправда, пока обмен стоит (T62, круг 81).
  const waits = status === "queued" || status === "taken";
  return waits ? <OnecLate what={props.what} otherwise={line} /> : line;
}

// Окно «На кого документы» стоит перед самим документом или меняет прежний выбор (D-331).
const BUYER_STEPS: Partial<Record<Exclude<Dialog, null>, BuyerStep>> = {
  bill_buyer: "/onec-bill",
  sale_buyer: "/onec-sale",
  buyer: "/onec-buyer",
};

// Окно действия: решение РОП, отмена, документ 1С, отправка, оплата, отгрузка.
function ActionWindow(props: {
  kind: Exclude<Dialog, null>;
  order: Order;
  busy: boolean;
  error: string;
  line?: OrderLine | null;
  // Проверка оплат (T35): окно «Отметить оплату» показывает найденную оплату 1С.
  payInfo: boolean;
  // Право задать условия клиента (РОП, директор).
  canTerms: boolean;
  onClose: () => void;
  onRun: (path: string, body?: object) => Promise<void>;
  onUpload: (file: File, kind: string) => Promise<void>;
}) {
  const { kind, order } = props;
  const openClient = useContext(OpenClient);
  const [note, setNote] = useState("");
  const [reason, setReason] = useState("client_refused");
  const asks = useWaitQuestion(reason, order.waits ?? [], o.cancelWaits);
  const [fileKind, setFileKind] = useState(() => nextFileKind(order));
  const [file, setFile] = useState<File | null>(null);
  const documents = papersOf(order.files);
  const [pick, setPick] = useState(documents.length ? String(documents[0].id) : "");
  // Кому из людей клиента. Пусто — на основной телефон.
  const [person, setPerson] = useState<Addressee>({ contact_id: null });

  const titles = {
    decide: o.decideTitle,
    cancel: o.cancelTitle,
    ask_cancel: o.cancelTitle,
    upload: o.uploadTitle,
    send: o.sendTitle,
    quality: o.quality.title,
    ship: o.shipTitle,
    shipping: o.shipping.title,
    pay: o.actions.pay,
    missing: o.missingTitle,
    reduce: o.reduce.title,
    bill_buyer: o.onecBuyer.title,
    sale_buyer: o.onecBuyer.title,
    buyer: o.onecBuyer.title,
  };
  const failed = props.error && <ErrorLine text={props.error} />;
  const buyerStep = BUYER_STEPS[kind];
  return (
    <Modal title={titles[kind]} onClose={props.onClose}>
      <div className="form">
        {kind === "decide" && (
          <>
            <ul className="order-facts">
              {order.checks.filter(decides).map((item) => (
                <li key={item.code}>{checkText(item)}</li>
              ))}
            </ul>
            {/* Условия задают в карточке клиента, а окно решения об этом молчало (T62, круг 73). */}
            {props.canTerms && openClient && order.checks.some((c) => c.code === "no_terms") && (
              <p className="form-hint">
                {o.decideTerms}{" "}
                <button className="link" type="button" onClick={() => openClient(order.client_id)}>
                  {o.decideTermsOpen}
                </button>
              </p>
            )}
            <label className="field">
              <span>{o.decideNote}</span>
              <LongText
                rows={3}
                limit={500}
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
              <small>{o.decideRejectHint}</small>
            </label>
            {failed}
            <div className="actions">
              <button
                className="ghost danger with-icon"
                type="button"
                disabled={props.busy || !note.trim()}
                onClick={() => void props.onRun("/decide", { approve: false, note })}
              >
                <RotateCcw aria-hidden="true" />
                {o.actions.reject}
              </button>
              <button
                className="primary compact"
                type="button"
                disabled={props.busy}
                onClick={() => void props.onRun("/decide", { approve: true, note })}
              >
                <Check aria-hidden="true" />
                {o.actions.approve}
              </button>
            </div>
          </>
        )}
        {(kind === "cancel" || kind === "ask_cancel") && (
          <>
            {kind === "ask_cancel" && <p>{o.askCancelHint}</p>}
            {order.onec_sale?.status === "done" && !order.onec_sale.gone && (
              <p className="muted">{o.cancelWaybill}</p>
            )}
            <label className="field">
              <span>{o.cancelReason}</span>
              <select value={reason} onChange={(event) => setReason(event.target.value)}>
                {Object.entries(t.orderCancel).map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>{o.cancelNote}</span>
              <LongText
                line
                limit={255}
                value={note}
                onChange={(event) => setNote(event.target.value)}
              />
            </label>
            {asks.block}
            {failed}
            <div className="actions">
              <button
                className="primary compact danger"
                type="button"
                disabled={props.busy}
                onClick={() =>
                  void props.onRun(kind === "cancel" ? "/cancel" : "/ask-cancel", {
                    ...{ reason, note },
                    ...asks.body,
                  })
                }
              >
                <Ban aria-hidden="true" />
                {kind === "cancel" ? o.actions.cancel : o.actions.ask}
              </button>
            </div>
          </>
        )}
        {kind === "upload" && (
          <>
            {order.stage === "reserve" && <p className="muted">{o.uploadHint}</p>}
            <label className="field">
              <span>{o.uploadKind}</span>
              <select value={fileKind} onChange={(event) => setFileKind(event.target.value)}>
                {["invoice", "waybill", "other"].map((code) => (
                  <option key={code} value={code}>
                    {t.orderFileKinds[code]}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>{o.uploadFile}</span>
              <FilePick accept=".pdf,.jpg,.jpeg,.png,.doc,.docx,.xls,.xlsx" onPick={setFile} />
            </label>
            {failed}
            <div className="actions">
              <button
                className="primary compact"
                type="button"
                disabled={props.busy || !file}
                onClick={() => file && void props.onUpload(file, fileKind)}
              >
                <FileUp aria-hidden="true" />
                {props.busy ? t.sendingFile(1, 1) : o.actions.upload}
              </button>
            </div>
          </>
        )}
        {kind === "send" && (
          <>
            <p className="muted">
              {o.sendHint}
              {order.stage === "documents" && ` ${o.sendMovesHint}`}
            </p>
            <RecipientField clientId={order.client_id} value={person} onChange={setPerson} />
            <label className="field">
              <span>{o.sendFile}</span>
              <select value={pick} onChange={(event) => setPick(event.target.value)}>
                {documents.map((item) => (
                  <option key={item.id} value={item.id}>
                    {fileTitle(item)}
                  </option>
                ))}
                <option value="">{o.copy}</option>
              </select>
            </label>
            <label className="field">
              <span>{o.sendCaption}</span>
              <LongText
                rows={3}
                limit={1000}
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
            </label>
            {failed}
            <div className="actions">
              <button
                className="primary compact"
                type="button"
                disabled={props.busy}
                onClick={() =>
                  void props.onRun("/send", {
                    file_id: pick ? Number(pick) : null,
                    caption: note,
                    ...person,
                  })
                }
              >
                <Send aria-hidden="true" />
                {o.actions.send}
              </button>
            </div>
          </>
        )}
        {kind === "quality" && (
          <QualityForm
            order={order}
            busy={props.busy}
            failed={failed}
            onSend={(body) => void props.onRun("/quality/send", body)}
          />
        )}
        {kind === "missing" && props.line && (
          <>
            <p>
              <b>{props.line.name}</b> <span className="muted">{props.line.code}</span>
            </p>
            <p className="muted">{o.missingHint}</p>
            <label className="field">
              <span>{o.missingNote}</span>
              <LongText
                rows={2}
                limit={200}
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
            </label>
            {failed}
            <div className="actions">
              <button
                className="primary compact danger"
                type="button"
                disabled={props.busy}
                onClick={() =>
                  void props.onRun("/missing", { line_id: props.line?.id, missing: true, note })
                }
              >
                <PackageX aria-hidden="true" />
                {o.actions.missing}
              </button>
            </div>
          </>
        )}
        {kind === "reduce" && props.line && (
          <ReduceForm
            order={order}
            line={props.line}
            busy={props.busy}
            failed={failed}
            onSave={(body) => props.onRun("/reduce", body)}
          />
        )}
        {buyerStep && (
          <BuyerForm
            order={order}
            step={buyerStep}
            busy={props.busy}
            failed={failed}
            onSave={(body) => void props.onRun(buyerStep, body)}
          />
        )}
        {kind === "shipping" && (
          <ShipForm
            order={order}
            busy={props.busy}
            failed={failed}
            onSave={(body) => props.onRun("/shipping", body)}
          />
        )}
        {kind === "ship" && (
          <>
            <p className="muted">{o.shipHint}</p>
            <label className="field">
              <span>{o.shipNote}</span>
              <LongText
                rows={2}
                limit={500}
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
            </label>
            {failed}
            <div className="actions">
              <button
                className="primary compact"
                type="button"
                disabled={props.busy}
                onClick={() => void props.onRun("/shipped", { note })}
              >
                <Truck aria-hidden="true" />
                {o.actions.ship}
              </button>
            </div>
          </>
        )}
        {kind === "pay" && (
          <>
            <p>
              {o.title(order.id)}
              {DOT}
              {nameText(order.client_name)}
              {DOT}
              <b className="num">{money(order.total)}</b>
            </p>
            <p className="muted">{o.actionHints.pay}</p>
            {props.payInfo && <OrderPay orderId={order.id} />}
            {failed}
            <div className="actions">
              <button
                className="primary compact"
                type="button"
                disabled={props.busy}
                onClick={() => void props.onRun("/paid")}
              >
                <Check aria-hidden="true" />
                {o.confirm}
              </button>
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}
