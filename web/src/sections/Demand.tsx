import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { PackageCheck, Plus, Search, X } from "lucide-react";
import { getJson, postJson } from "../api";
import { formatMoment } from "../format";
import { problemText, useDebounced } from "../hooks";
import { plainNumber } from "../orders";
import { t } from "../strings";
import type {
  OrderLine,
  OrderSubstitute,
  Product,
  ProductPage,
  ProductRef,
  WaitingItem,
} from "../types";
import { ErrorLine, Modal } from "../ui";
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
}) {
  const { item } = props;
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
        quantity: quantity.replace(",", "."),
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
  const { turn, onChanged } = props;

  useEffect(() => {
    let active = true;
    getJson<WaitingItem[]>(`${API}/waiting`)
      .then((items) => active && setRows(items.filter((row) => row.state === "arrived")))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn]);

  async function close(row: WaitingItem, done: boolean) {
    setBusy(true);
    setError("");
    try {
      await postJson(`${API}/waiting/${row.id}/${done ? "done" : "cancel"}`);
      onChanged();
    } catch (problem) {
      setError(problemText(problem));
    }
    setBusy(false);
  }

  if (rows.length === 0 && !error) return null;
  return (
    <section className="day-block">
      <h2>
        {d.arrived}
        <span className="num">{rows.length}</span>
      </h2>
      {error && <ErrorLine text={error} />}
      {rows.map((row) => {
        const quantity = plainNumber(row.quantity);
        return (
          <article key={row.id} className="arrived-card">
            <PackageCheck aria-hidden="true" />
            <div className="arrived-text">
              <b>{row.client}</b>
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
          </article>
        );
      })}
    </section>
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
  const query = useDebounced(text.trim());
  const [found, setFound] = useState<Product[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!query) return;
    let active = true;
    getJson<ProductPage>("/api/v1/products", { q: query, limit: 8 })
      .then((page) => active && setFound(page.items))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [query]);

  const taken = new Set([props.product.id, ...rows.map((row) => row.id)]);
  // Пустой поиск — пустой список: прошлый ответ не показывается.
  const offer = query ? found.filter((row) => !taken.has(row.id)) : [];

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
