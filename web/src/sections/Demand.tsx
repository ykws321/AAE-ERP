import { useContext, useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { MessageCircleQuestion, PackageCheck, PackageX, Plus, Search, X } from "lucide-react";
import { getJson, postJson } from "../api";
import { DOT, cleanNumber, formatCount, formatMoment } from "../format";
import { problemText, refusal, useAgain, useSearch, PICK } from "../hooks";
import { OpenDialog, OpenSection } from "../nav";
import { plainNumber } from "../orders";
import { t } from "../strings";
import type {
  OrderLine,
  OrderSubstitute,
  Product,
  ProductAsk,
  ProductPage,
  ProductPair,
  ProductRef,
  PurchaseTask,
  RoleDay,
  WaitingItem,
} from "../types";
import { nameText } from "../dialogName";
import { offerUndo } from "../undo";
import {
  Empty,
  ErrorLine,
  FaultLine,
  Modal,
  PageHint,
  Reading,
  SearchNote,
  SearchCut,
} from "../ui";
import type { Fault } from "../ui";
import ClientName from "./ClientName";
import OrderName from "./OrderName";
import WriteButton from "./WriteButton";

// Замены, лист ожидания и упущенный спрос (S35, D-141; вкладка «Товары и документы»).
const API = "/api/v1/demand";
const d = t.demand;

// Под строкой черновика, где товара не хватает: замены со свободным остатком,
// «Сообщить о поступлении» и «Отказ клиента».
export function LineDemand(props: {
  item: OrderLine;
  waiting: boolean;
  busy: boolean;
  onReplace: (row: OrderSubstitute) => void;
  onWait: () => void;
  onLost: () => void;
  refused: ReactNode;
}) {
  const { item } = props;
  // Товара больше нет в каталоге: ждать его и записать отказ сервер не даёт. Остаются замены.
  if (item.gone && item.substitutes.length === 0) return null;
  return (
    <div className="line-demand">
      {item.substitutes.length > 0 && (
        <span className="line-demand-swaps">
          <span>{d.substitutes}</span>
          {item.substitutes.map((row) => (
            <button
              key={row.product_id}
              type="button"
              className="chip"
              title={d.replace(row.name)}
              aria-label={d.replace(row.name)}
              disabled={props.busy}
              onClick={() => props.onReplace(row)}
            >
              {d.substitute(row.name, plainNumber(row.free), row.unit)}
            </button>
          ))}
        </span>
      )}
      {!item.gone && (
        <span className="line-demand-actions">
          {props.waiting ? (
            <span className="badge status-active">{d.waiting}</span>
          ) : (
            <button
              className="ghost compact"
              type="button"
              disabled={props.busy}
              onClick={props.onWait}
            >
              {d.wait}
            </button>
          )}
          <button
            className="ghost compact"
            type="button"
            disabled={props.busy}
            onClick={props.onLost}
          >
            {d.lost}
          </button>
        </span>
      )}
      {props.refused}
    </div>
  );
}

// Отказ клиента: причина и количество. Отказ уходит в отчёт «Товары», строка — из заказа.
export function LostWindow(props: {
  orderId: number;
  item: OrderLine;
  onClose: () => void;
  onDone: () => void;
}) {
  const { item } = props;
  const [reason, setReason] = useState("no_stock");
  const [quantity, setQuantity] = useState(plainNumber(item.quantity, false));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await postJson(`${API}/lost`, {
        order_id: props.orderId,
        product_id: item.product_id,
        quantity: cleanNumber(quantity),
        reason,
      });
      props.onDone();
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal title={d.lostTitle(item.name)} onClose={props.onClose}>
      <form className="form card-form" onSubmit={(event) => void submit(event)}>
        <p className="form-hint">{d.lostHint}</p>
        <label className="field">
          <span>{d.reason}</span>
          <select value={reason} onChange={(event) => setReason(event.target.value)}>
            {Object.entries(d.reasons).map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>{d.quantity(item.unit)}</span>
          <input
            className="num"
            inputMode="decimal"
            value={quantity}
            onChange={(event) => setQuantity(event.target.value)}
          />
        </label>
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy}>
            {busy ? d.saving : d.save}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// Экран дня: товар из листа ожидания пришёл. «Написать» открывает диалог с черновиком.
export function ArrivedBlock(props: { turn: number; onChanged: () => void }) {
  const [rows, setRows] = useState<WaitingItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Карточка, где отказал сервер: строка над списком уходила за край экрана (T62, круг 44).
  const [fault, setFault] = useState<Fault>(null);
  const [again, retry] = useAgain(setError);
  const { turn, onChanged } = props;

  useEffect(() => {
    let active = true;
    getJson<WaitingItem[]>(`${API}/waiting`)
      .then((items) => {
        if (!active) return;
        setRows(items.filter((row) => row.state === "arrived"));
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn, again]);

  async function close(row: WaitingItem, done: boolean) {
    setBusy(true);
    setFault(null);
    try {
      const url = `${API}/waiting/${row.id}`;
      await postJson(`${url}/${done ? "done" : "cancel"}`);
      const text = done ? t.undo.told : t.undo.waitingOff;
      offerUndo(
        text(nameText(row.client), row.product),
        () => postJson(`${url}/reopen`),
        onChanged,
      );
      onChanged();
    } catch (problem) {
      setFault(refusal(String(row.id), problem));
    }
    setBusy(false);
  }

  if (rows.length === 0 && !error) return null;
  return (
    <section className="day-block">
      <h2>
        {d.arrived}
        {rows.length > 0 && <span className="num">{rows.length}</span>}
      </h2>
      {error && <ErrorLine text={error} onRetry={retry} />}
      {rows.map((row) => {
        const quantity = plainNumber(row.quantity);
        return (
          <article key={row.id} className="arrived-card">
            <PackageCheck aria-hidden="true" />
            <div className="arrived-text">
              <b>
                <ClientName id={row.client_id} name={row.client} />
              </b>
              <span className="num">{d.arrivedLine(row.product, quantity, row.unit)}</span>
              {row.arrived_at && (
                <small className="num">{d.arrivedAt(formatMoment(row.arrived_at))}</small>
              )}
            </div>
            <span className="arrived-actions">
              <WriteButton
                clientId={row.client_id}
                text={d.draft(row.product, quantity, row.unit)}
              />
              <button
                className="ghost compact"
                type="button"
                disabled={busy}
                onClick={() => void close(row, true)}
              >
                {d.done}
              </button>
              <button
                className="ghost compact"
                type="button"
                disabled={busy}
                onClick={() => void close(row, false)}
              >
                {d.cancel}
              </button>
            </span>
            <FaultLine
              fault={fault}
              at={String(row.id)}
              onFresh={() => {
                setFault(null);
                onChanged();
              }}
            />
          </article>
        );
      })}
    </section>
  );
}

// Форма заказа: что ещё берут с товарами заказа (S80). Только пары, которые принял человек.
export function Companions(props: { ids: number[]; onPick: (id: number) => Promise<void> }) {
  const [rows, setRows] = useState<ProductRef[]>([]);
  const [busy, setBusy] = useState(false);
  const key = props.ids.join(",");

  useEffect(() => {
    if (!key) return;
    let active = true;
    getJson<ProductRef[]>(`${API}/companions?ids=${key.replaceAll(",", "&ids=")}`)
      .then((items) => active && setRows(items))
      .catch(() => {
        // Подсказка. Ошибка её чтения не мешает собрать заказ.
      });
    return () => {
      active = false;
    };
  }, [key]);

  // Заказ пуст или товар уже добавлен: прошлая подсказка не показывается.
  const shown = key ? rows.filter((row) => !props.ids.includes(row.id)) : [];
  if (shown.length === 0) return null;
  return (
    <div className="order-frequent">
      <span>{d.companions}</span>
      {shown.map((row) => (
        <button
          key={row.id}
          type="button"
          className="chip"
          title={d.companionHint}
          disabled={busy}
          onClick={() => {
            setBusy(true);
            void props.onPick(row.id).finally(() => setBusy(false));
          }}
        >
          <Plus aria-hidden="true" />
          {row.name}
        </button>
      ))}
    </div>
  );
}

// Столько вопросов видно сразу: день не превращается в длинный список.
const ASKS_SHOWN = 3;

// Экран дня: клиент спросил товар, которого нет (S80). Менеджер пишет отказ или закрывает.
export function AskBlock(props: { turn: number; onChanged: () => void }) {
  const [rows, setRows] = useState<ProductAsk[]>([]);
  const [open, setOpen] = useState<ProductAsk | null>(null);
  const [all, setAll] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [fault, setFault] = useState<Fault>(null);
  const [again, retry] = useAgain(setError);
  const openDialog = useContext(OpenDialog);
  const { turn, onChanged } = props;

  useEffect(() => {
    let active = true;
    getJson<ProductAsk[]>(`${API}/asks`)
      .then((items) => {
        if (!active) return;
        setRows(items);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn, again]);

  async function drop(row: ProductAsk) {
    setBusy(true);
    setFault(null);
    try {
      const url = `${API}/asks/${row.id}`;
      setRows(await postJson<ProductAsk[]>(url, { log: false }));
      const text = t.undo.ask(nameText(row.client), row.name);
      offerUndo(text, () => postJson(`${url}/reopen`), onChanged);
      onChanged();
    } catch (problem) {
      setFault({ at: String(row.id), text: problemText(problem) });
    }
    setBusy(false);
  }

  if (rows.length === 0 && !error) return null;
  return (
    <section className="day-block">
      <h2>
        {d.asks}
        {rows.length > 0 && <span className="num">{rows.length}</span>}
      </h2>
      {error && <ErrorLine text={error} onRetry={retry} />}
      {rows.slice(0, all ? rows.length : ASKS_SHOWN).map((row) => (
        <article key={row.id} className="arrived-card">
          <MessageCircleQuestion aria-hidden="true" />
          <div className="arrived-text">
            <b>{nameText(row.client)}</b>
            <span>{row.text}</span>
            <small className="num">
              {[
                row.product ? d.askNoStock(row.product) : `${row.name}: ${d.askAbsent}`,
                formatMoment(row.sent_at),
              ].join(DOT)}
            </small>
          </div>
          <span className="arrived-actions">
            <button className="ghost compact" type="button" onClick={() => setOpen(row)}>
              {d.askLog}
            </button>
            <button
              className="ghost compact"
              type="button"
              onClick={() => openDialog(row.dialog_id)}
            >
              {d.askOpen}
            </button>
            <button
              className="ghost compact"
              type="button"
              disabled={busy}
              onClick={() => void drop(row)}
            >
              {d.askDrop}
            </button>
          </span>
          <FaultLine fault={fault} at={String(row.id)} />
        </article>
      ))}
      {!all && rows.length > ASKS_SHOWN && (
        <button className="ghost compact" type="button" onClick={() => setAll(true)}>
          {d.askMore(rows.length - ASKS_SHOWN)}
        </button>
      )}
      {open && (
        <AskWindow
          row={open}
          onClose={() => setOpen(null)}
          onDone={(items) => {
            setOpen(null);
            setRows(items);
            onChanged();
          }}
        />
      )}
    </section>
  );
}

function AskWindow(props: {
  row: ProductAsk;
  onClose: () => void;
  onDone: (rows: ProductAsk[]) => void;
}) {
  const { row } = props;
  const [quantity, setQuantity] = useState("");
  // Как в новом заказе: по умолчанию «С документами».
  const [docs, setDocs] = useState("with");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const body = { log: true, quantity: cleanNumber(quantity), docs };
      props.onDone(await postJson<ProductAsk[]>(`${API}/asks/${row.id}`, body));
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal title={d.askTitle(row.product || row.name)} onClose={props.onClose}>
      <form className="form card-form" onSubmit={(event) => void submit(event)}>
        <p className="form-hint">{d.askHint}</p>
        <label className="field">
          <span>{d.quantity(row.unit)}</span>
          <input
            className="num"
            inputMode="decimal"
            required
            value={quantity}
            onChange={(event) => setQuantity(event.target.value)}
          />
        </label>
        <label className="field">
          <span>{d.askDocs}</span>
          <select value={docs} onChange={(event) => setDocs(event.target.value)}>
            {Object.entries(t.orderDocs).map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        </label>
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy}>
            {busy ? d.saving : d.save}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// «Товары» → «Пары товаров» (S80): закуп отвечает на каждую пару из продаж 1С.
// onTotal: число у «Пары товаров» в колонке представлений меняется вместе со списком.
export function PairsView({ onTotal }: { onTotal?: (total: number) => void }) {
  const [data, setData] = useState<{ total: number; items: ProductPair[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState<Fault>(null);
  const [lost, setLost] = useState("");
  const [round, setRound] = useState(0);
  const total = data?.total;
  useEffect(() => {
    if (total !== undefined) onTotal?.(total);
  }, [total, onTotal]);

  useEffect(() => {
    let active = true;
    getJson<{ total: number; items: ProductPair[] }>(`${API}/pairs`)
      .then((page) => {
        if (!active) return;
        setData(page);
        setLost("");
      })
      .catch((problem) => active && setLost(problemText(problem)));
    return () => {
      active = false;
    };
  }, [round]);

  async function answer(row: ProductPair, accept: boolean) {
    setBusy(true);
    setFault(null);
    try {
      const url = `${API}/pairs/${row.id}`;
      setData(await postJson(url, { accept }));
      const said = accept ? d.pairAccept[row.kind] : d.pairReject;
      const text = d.pairLabel(said, row.product.name, row.other.name);
      offerUndo(
        text,
        () => postJson(`${url}/reopen`),
        () => setRound((value) => value + 1),
      );
    } catch (problem) {
      setFault(refusal(String(row.id), problem));
    }
    setBusy(false);
  }

  return (
    <>
      <PageHint text={d.pairsHint} />
      {!data && <Reading error={lost} onRetry={() => setRound((value) => value + 1)} />}
      {data && data.total === 0 && <Empty title={d.pairsNone} hint={d.pairsNoneHint} />}
      {data && data.total > 0 && (
        <>
          <p className="muted num">{d.pairsCount(data.total)}</p>
          <ul className="pair-list">
            {data.items.map((row) => (
              <li key={row.id}>
                <span className="badge">{d.pairKinds[row.kind]}</span>
                <div className="pair-text">
                  <b>{row.product.name}</b>
                  <span>
                    {/* 2 названия друг под другом не говорили, какой товар вместо какого (T62). */}
                    <small>{d.pairOther[row.kind]}</small> <b>{row.other.name}</b>
                  </span>
                  <small className="num">{d.pairText(row.kind, row.clients)}</small>
                </div>
                <span className="pair-actions">
                  <button
                    className="ghost compact"
                    type="button"
                    disabled={busy}
                    aria-label={d.pairLabel(
                      d.pairAccept[row.kind],
                      row.product.name,
                      row.other.name,
                    )}
                    onClick={() => void answer(row, true)}
                  >
                    {d.pairAccept[row.kind]}
                  </button>
                  <button
                    className="ghost compact"
                    type="button"
                    disabled={busy}
                    aria-label={d.pairLabel(d.pairReject, row.product.name, row.other.name)}
                    onClick={() => void answer(row, false)}
                  >
                    {d.pairReject}
                  </button>
                </span>
                <FaultLine
                  fault={fault}
                  at={String(row.id)}
                  onFresh={() => {
                    setFault(null);
                    setRound((value) => value + 1);
                  }}
                />
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

// Замены товара: закуп (справочник, РОП) задаёт их вручную. Список заменяет прежний целиком.
export function SubstitutesWindow(props: {
  product: Product;
  onClose: () => void;
  onSaved: (rows: ProductRef[]) => void;
}) {
  const [rows, setRows] = useState<ProductRef[]>(props.product.substitutes);
  const [text, setText] = useState("");
  const search = useSearch<Product>(text, (q) =>
    getJson<ProductPage>("/api/v1/products", { q, limit: PICK.few }).then((page) => page.items),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const taken = new Set([props.product.id, ...rows.map((row) => row.id)]);
  const offer = search.rows.filter((row) => !taken.has(row.id));

  async function save() {
    setBusy(true);
    setError("");
    try {
      const saved = await postJson<ProductRef[]>(
        `/api/v1/products/${props.product.id}/substitutes`,
        {
          ids: rows.map((row) => row.id),
        },
      );
      props.onSaved(saved);
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal title={d.title(props.product.name)} onClose={props.onClose}>
      <div className="form card-form">
        <p className="form-hint">{d.hint}</p>
        {rows.length === 0 ? (
          <p className="muted">{d.none}</p>
        ) : (
          <ul className="swap-list">
            {rows.map((row) => (
              <li key={row.id}>
                <span>
                  <b>{row.name}</b>
                  <small className="num">{row.code}</small>
                </span>
                <button
                  className="icon-button"
                  type="button"
                  aria-label={d.remove(row.name)}
                  title={d.remove(row.name)}
                  onClick={() => setRows(rows.filter((item) => item.id !== row.id))}
                >
                  <X aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        )}
        <label className="search">
          <Search aria-hidden="true" />
          <input
            type="search"
            value={text}
            placeholder={d.searchHint}
            aria-label={d.searchHint}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        <SearchNote search={search} none={t.lookup.noProduct} left={offer.length} />
        {offer.length > 0 && (
          <ul className="swap-list found">
            {offer.map((row) => (
              <li key={row.id}>
                <button
                  className="link with-icon"
                  type="button"
                  aria-label={d.add(row.name)}
                  onClick={() => {
                    setRows([
                      ...rows,
                      { id: row.id, code: row.code, name: row.name, unit: row.unit },
                    ]);
                    setText("");
                  }}
                >
                  <Plus aria-hidden="true" />
                  <span>
                    <b>{row.name}</b>
                    <small className="num">{row.code}</small>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
        <SearchCut search={search} limit={PICK.few} />
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button
            className="primary compact"
            type="button"
            disabled={busy}
            onClick={() => void save()}
          >
            {d.saveList}
          </button>
        </div>
      </div>
    </Modal>
  );
}

// Экран закупа (S65, D-147): РОП и менеджеры по закупу. Отметка «Товара нет» в заказе
// даёт задачу. «Заказали у поставщика» видит менеджер в строке заказа. Задачу закрывает
// поступление товара в 1С, его оприходует бухгалтер.
export function PurchaseBlock(props: {
  turn: number;
  onChanged: () => void;
  onOpen: (orderId: number) => void;
  showEmpty?: boolean;
}) {
  const [answer, setAnswer] = useState<PurchaseTask[] | null>(null);
  const rows = answer ?? [];
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [closing, setClosing] = useState<PurchaseTask | null>(null);
  const { turn } = props;

  useEffect(() => {
    let active = true;
    getJson<PurchaseTask[]>("/api/v1/orders/purchases")
      .then((items) => {
        if (!active) return;
        setAnswer(items);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn, again]);

  if (rows.length === 0 && !error && !props.showEmpty) return null;
  return (
    <section className="day-block">
      <h2>
        {d.purchases}
        {/* «0» до ответа читается как «задач нет». */}
        {answer && <span className="num">{answer.length}</span>}
      </h2>
      {(error || !answer) && <Reading error={error} onRetry={retry} />}
      {answer?.length === 0 && !error && <p className="muted">{d.purchasesNone}</p>}
      {rows.map((row) => (
        <article key={row.line_id} className="arrived-card">
          <PackageX aria-hidden="true" />
          <div className="arrived-text">
            <b className="num">
              {d.purchaseLine(row.product, plainNumber(row.quantity), row.unit)}
            </b>
            <span>
              <OrderName id={row.order_id} text={d.purchaseFrom(row.order_id)} />
              {DOT}
              {nameText(row.client)}
            </span>
            <small className="num">
              {d.purchaseMark(
                row.missing_at ? formatMoment(row.missing_at) : "",
                row.missing_by,
                row.missing_note,
              )}
            </small>
            {row.ordered_at && (
              <small className="num">
                {d.purchaseOrdered(formatMoment(row.ordered_at), row.ordered_by, row.note)}
              </small>
            )}
          </div>
          <span className="arrived-actions">
            {row.ordered_at ? (
              <>
                <span className="badge">{d.purchaseWaitReceipt}</span>
                <button className="ghost compact" type="button" onClick={() => setClosing(row)}>
                  {d.purchaseEdit}
                </button>
              </>
            ) : (
              <button className="primary compact" type="button" onClick={() => setClosing(row)}>
                {d.purchaseDone}
              </button>
            )}
            <button
              className="ghost compact"
              type="button"
              onClick={() => props.onOpen(row.order_id)}
            >
              {d.openOrder}
            </button>
          </span>
        </article>
      ))}
      {closing && (
        <PurchaseWindow
          row={closing}
          onClose={() => setClosing(null)}
          onDone={() => {
            setClosing(null);
            props.onChanged();
          }}
        />
      )}
    </section>
  );
}

// «Заказали у поставщика» и правка этой отметки: новый срок или снятие, если ошиблись строкой.
function PurchaseWindow(props: { row: PurchaseTask; onClose: () => void; onDone: () => void }) {
  const { row, onDone } = props;
  const made = row.ordered_at !== null;
  const [note, setNote] = useState(row.note);
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState<Fault>(null);

  async function send(ordered: boolean) {
    setBusy(true);
    setFault(null);
    const path = `/api/v1/orders/${row.order_id}/purchase-${made ? "change" : "ordered"}`;
    try {
      await postJson(path, { line_id: row.line_id, note, ...(made && { ordered }) });
      onDone();
    } catch (problem) {
      setFault(refusal("save", problem));
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void send(true);
  }

  return (
    <Modal
      title={made ? d.purchaseEditTitle(row.product) : d.purchaseTitle(row.product)}
      onClose={props.onClose}
    >
      <form className="form card-form" onSubmit={submit}>
        <p className="form-hint">{made ? d.purchaseEditHint : d.purchaseHint}</p>
        <label className="field">
          <span>{d.purchaseNote}</span>
          <textarea
            rows={2}
            maxLength={200}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        </label>
        <FaultLine fault={fault} at="save" onFresh={onDone} />
        <div className="actions">
          {made && (
            <button
              className="ghost compact"
              type="button"
              disabled={busy}
              onClick={() => void send(false)}
            >
              {d.purchaseUndo}
            </button>
          )}
          <button className="primary compact" type="submit" disabled={busy}>
            {made ? d.purchaseSave : d.purchaseDone}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// Что закупить (T62, круг 74): экран закупщика показывал только ссылку на отчёт.
export function BuyBlock({ buy }: { buy: NonNullable<RoleDay["to_buy"]> }) {
  const open = useContext(OpenSection);
  return (
    <section className="day-block">
      <h2>
        {t.reportPanels.purchase}
        <span className="num">{formatCount(buy.count)}</span>
      </h2>
      {buy.count === 0 && <p className="muted">{d.buyNone}</p>}
      <ul className="task-list">
        {buy.rows.map((row) => (
          <li key={row.product_id}>
            <span>
              <b>{row.product}</b>
              <small className="num">
                {d.buyWhy(
                  row.stock_qty === null ? null : plainNumber(row.stock_qty),
                  plainNumber(row.week_qty),
                  row.unit,
                )}
              </small>
            </span>
            <b className="num">{d.buyLine(plainNumber(row.order_qty), row.unit)}</b>
          </li>
        ))}
      </ul>
      <p className="day-line">
        <button className="ghost compact" type="button" onClick={() => open("reports", "purchase")}>
          {buy.count > buy.rows.length ? d.buyAll(buy.count) : t.day.openPurchase}
        </button>
      </p>
    </section>
  );
}
