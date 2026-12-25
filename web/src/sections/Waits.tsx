import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Hourglass, PackageCheck, PackageX, Plus, Search } from "lucide-react";
import { getJson, postJson } from "../api";
import { nameText } from "../dialogName";
import {
  DOT,
  cleanNumber,
  fold,
  formatCount,
  formatMoment,
  momentFact,
  plainNumber,
} from "../format";
import { problemText, refusal, useAgain } from "../hooks";
import { useKept } from "../place";
import { t } from "../strings";
import type { ProductRef, WaitingItem } from "../types";
import { offerUndo } from "../undo";
import { Empty, ErrorLine, FaultLine, Modal, Reading } from "../ui";
import type { Fault } from "../ui";
import ClientName from "./ClientName";
import ProductSearch from "./ProductSearch";
import WriteButton from "./WriteButton";

// Лист ожидания (T62, круг 93, D-312): кто и чего ждёт. Раньше запись была видна только в день
// прихода, и ни менеджер, ни РОП не знали, сколько клиентов ждут и что им обещали. 1 карточка
// стоит в «Заказах», в карточке клиента и на экране дня.
const API = "/api/v1/demand/waiting";
const w = t.waits;
const d = t.demand;

// Менеджеру есть что сказать клиенту: товар пришёл или закупа не будет.
const hasNews = (row: WaitingItem) =>
  row.state === "arrived" || (row.state === "waiting" && row.supply === "refused");

// Товара свободно меньше, чем ждёт клиент: часть можно предложить уже сейчас.
const part = (row: WaitingItem) =>
  Number(row.free ?? 0) > 0 && Number(row.free) < Number(row.quantity);

// Пришёл, но до клиента его разобрали. CRM вернёт запись в ожидание при ближайшей сверке.
const sold = (row: WaitingItem) =>
  row.state === "arrived" && typeof row.free === "string" && Number(row.free) <= 0;

// Заказ, в котором клиент уже берёт этот товар. Остаток сверх заказа ждёт своего заказа.
const placed = (row: WaitingItem) =>
  row.order_id !== null &&
  !row.rest &&
  !["", "closed", "cancelled"].includes(row.order_stage ?? "");

// Текст для клиента под нынешнее положение дел. Менеджер правит его перед отправкой.
function draftFor(row: WaitingItem): string {
  if (part(row)) return w.draftPart(row.product, plainNumber(row.free ?? ""), row.unit);
  if (sold(row)) return "";
  if (row.state === "arrived") return d.draft(row.product, plainNumber(row.quantity), row.unit);
  if (row.supply === "refused") return w.draftNone(row.product);
  if (row.supply === "ordered") return w.draftSoon(row.product);
  return "";
}

// Что сейчас с товаром. Красное — ждать нечего или товара меньше, чем просили.
function StateLine({ row }: { row: WaitingItem }) {
  if (row.gone) return <small className="late">{w.gone}</small>;
  if (sold(row)) return <small className="late">{w.sold}</small>;
  const free = plainNumber(row.free ?? "");
  if (row.state === "arrived") {
    if (part(row)) return <small className="late num">{w.part(free, row.unit)}</small>;
    return (
      <small className="num">
        {[
          row.arrived_at && d.arrivedAt(formatMoment(row.arrived_at)),
          row.free && w.free(free, row.unit),
        ]
          .filter(Boolean)
          .join(DOT)}
      </small>
    );
  }
  return (
    <>
      {row.supply === "refused" ? (
        <small className="late">{w.refused(row.supply_note ?? "")}</small>
      ) : (
        <small className="num">
          {row.supply === "ordered"
            ? d.purchaseOrdered(
                formatMoment(row.supply_at ?? null),
                row.supply_by ?? "",
                row.supply_note ?? "",
              )
            : w.silent}
        </small>
      )}
      {part(row) && <small className="num">{w.now(free, row.unit)}</small>}
    </>
  );
}

export function WaitCard(props: {
  row: WaitingItem;
  // Карточка клиента: имя уже стоит в её шапке.
  inClient?: boolean;
  canWrite: boolean;
  onOpen: (orderId: number) => void;
  onChanged: () => void;
}) {
  const { row, inClient, onChanged } = props;
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState<Fault>(null);
  const url = `${API}/${row.id}`;
  const goods = d.arrivedLine(row.product, plainNumber(row.quantity), row.unit);
  const Icon = row.state === "arrived" ? PackageCheck : hasNews(row) ? PackageX : Hourglass;

  async function run(step: () => Promise<void>) {
    setBusy(true);
    setFault(null);
    try {
      await step();
    } catch (problem) {
      setFault(refusal("card", problem));
    }
    setBusy(false);
  }

  const close = (done: boolean) =>
    run(async () => {
      await postJson(`${url}/${done ? "done" : "cancel"}`);
      const text = done ? t.undo.told : t.undo.waitingOff;
      offerUndo(
        text(nameText(row.client), row.product),
        () => postJson(`${url}/reopen`),
        onChanged,
      );
      onChanged();
    });

  const order = () =>
    run(async () => {
      const made = await postJson<{ order_id: number }>(`${url}/order`);
      props.onOpen(made.order_id);
      onChanged();
    });

  return (
    <article className="arrived-card">
      <Icon aria-hidden="true" />
      <div className="arrived-text">
        {inClient ? (
          <b className="num">{goods}</b>
        ) : (
          <>
            <b>
              <ClientName id={row.client_id} name={row.client} />
            </b>
            <span className="num">{goods}</span>
          </>
        )}
        <StateLine row={row} />
        <small className="num">
          {[
            momentFact(w.since, row.created_at),
            t.orderDocs[row.docs],
            // Чья запись — важно тому, кто видит чужие.
            row.mine === false && (row.owner || t.waits.noOwner),
          ]
            .filter(Boolean)
            .join(DOT)}
        </small>
      </div>
      <span className="arrived-actions">
        {row.mine !== false && props.canWrite && (
          <WriteButton clientId={row.client_id} text={draftFor(row)} />
        )}
        {placed(row) ? (
          <button
            className="ghost compact"
            type="button"
            onClick={() => props.onOpen(row.order_id ?? 0)}
          >
            {t.orders.title(row.order_id ?? 0)}
          </button>
        ) : (
          row.mine !== false &&
          !row.gone &&
          // Закупать не будут: заказ на этот товар ждал бы вечно. Шаг — предложить замену.
          !(row.state === "waiting" && row.supply === "refused" && !part(row)) && (
            <button
              className={
                row.state === "arrived" && !sold(row) ? "primary compact" : "ghost compact"
              }
              type="button"
              disabled={busy}
              onClick={() => void order()}
            >
              {w.order}
            </button>
          )
        )}
        {hasNews(row) && row.can_close !== false && (
          <button
            className="ghost compact"
            type="button"
            disabled={busy}
            onClick={() => void close(true)}
          >
            {d.done}
          </button>
        )}
        {row.can_close !== false && (
          <button
            className="ghost compact"
            type="button"
            disabled={busy}
            onClick={() => void close(false)}
          >
            {d.cancel}
          </button>
        )}
      </span>
      <FaultLine
        fault={fault}
        at="card"
        onFresh={() => {
          setFault(null);
          onChanged();
        }}
      />
    </article>
  );
}

// «Заказы» → «Ждут товар». Менеджер видит свои записи, РОП — все.
export function WaitsTab(props: {
  turn: number;
  canWrite: boolean;
  onOpen: (orderId: number) => void;
  onChanged: () => void;
}) {
  const { rows, error, retry } = useWaits("/all", props.turn);
  const [text, setText] = useKept("orders.waits", "");
  if (!rows) return <Reading error={error} onRetry={retry} />;
  const words = fold(text).split(" ").filter(Boolean);
  const found = rows.filter((row) => {
    const own = fold(`${nameText(row.client)} ${row.product} ${row.owner ?? ""}`);
    return words.every((word) => own.includes(word));
  });
  return (
    <>
      {error && <ErrorLine text={error} onRetry={retry} />}
      {rows.length === 0 && !error && <Empty title={w.none} hint={w.noneHint} />}
      {rows.length > 0 && (
        <div className="toolbar">
          <label className="search">
            <Search aria-hidden="true" />
            <input
              type="search"
              value={text}
              placeholder={w.search}
              aria-label={w.search}
              onChange={(event) => setText(event.target.value)}
            />
          </label>
          <span className="count num">{w.count(found.length)}</span>
        </div>
      )}
      {rows.length > 0 && found.length === 0 && <Empty title={w.notFound} hint={w.notFoundHint} />}
      <div className="wait-list">
        {found.map((row) => (
          <WaitCard
            key={row.id}
            row={row}
            canWrite={props.canWrite}
            onOpen={props.onOpen}
            onChanged={props.onChanged}
          />
        ))}
      </div>
    </>
  );
}

// Чтение списка. «Повторить» показывает каждый, кто его зовёт.
function useWaits(path: string, turn: number, clientId?: number) {
  const [rows, setRows] = useState<WaitingItem[] | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [round, setRound] = useState(0);

  useEffect(() => {
    let active = true;
    getJson<WaitingItem[]>(`${API}${path}`, { client_id: clientId })
      .then((items) => {
        if (!active) return;
        setRows(items);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [path, turn, clientId, again, round]);

  return { rows, error, retry, reload: () => setRound((value) => value + 1) };
}

// Карточка клиента: чего он ждёт, и новая запись.
export function ClientWaits(props: {
  clientId: number;
  client: string;
  turn: number;
  onOpen: (orderId: number) => void;
}) {
  const { rows, error, retry, reload } = useWaits("", props.turn, props.clientId);
  const [adding, setAdding] = useState(false);
  if (error && !rows) return <ErrorLine text={error} onRetry={retry} />;
  if (!rows) return null;
  return (
    <div className="client-waits">
      {rows.length > 0 && (
        <h4>
          {w.inClient}
          <span className="num">{formatCount(rows.length)}</span>
        </h4>
      )}
      {rows.map((row) => (
        // «Написать» уже стоит в шапке карточки клиента.
        <WaitCard
          key={row.id}
          row={row}
          inClient
          canWrite={false}
          onOpen={props.onOpen}
          onChanged={reload}
        />
      ))}
      <button className="link with-icon" type="button" onClick={() => setAdding(true)}>
        <Plus aria-hidden="true" />
        {w.add}
      </button>
      {adding && (
        <NewWait
          clientId={props.clientId}
          client={props.client}
          onClose={(added) => {
            setAdding(false);
            if (added) reload();
          }}
        />
      )}
    </div>
  );
}

// Сколько товара ждут и нужны ли документы: запись в лист ожидания и отказ на вопрос клиента.
export function WaitFields(props: {
  unit: string;
  quantity: string;
  docs: string;
  onQuantity: (value: string) => void;
  onDocs: (value: string) => void;
}) {
  return (
    <>
      <label className="field">
        <span>{d.quantity(props.unit)}</span>
        <input
          className="num"
          inputMode="decimal"
          required
          value={props.quantity}
          onChange={(event) => props.onQuantity(event.target.value)}
        />
      </label>
      <label className="field">
        <span>{d.askDocs}</span>
        <select value={props.docs} onChange={(event) => props.onDocs(event.target.value)}>
          {Object.entries(t.orderDocs).map(([code, label]) => (
            <option key={code} value={code}>
              {label}
            </option>
          ))}
        </select>
      </label>
    </>
  );
}

// Клиент спросил товар, которого нет: по телефону, на встрече или вместо отказа. Раньше запись
// делали только из черновика заказа и из вопроса, который нашёл агент (T62, круг 94).
function NewWait(props: { clientId: number; client: string; onClose: (added: boolean) => void }) {
  const [product, setProduct] = useState<ProductRef | null>(null);
  const [quantity, setQuantity] = useState("");
  // Как в новом заказе: по умолчанию «С документами».
  const [docs, setDocs] = useState("with");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!product) return;
    setBusy(true);
    setError("");
    try {
      await postJson(API, {
        client_id: props.clientId,
        product_id: product.id,
        quantity: cleanNumber(quantity),
        docs,
      });
      props.onClose(true);
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal title={d.waitTitle(props.client)} onClose={() => props.onClose(false)}>
      <form className="form card-form" onSubmit={(event) => void submit(event)}>
        <p className="form-hint">{d.waitHint}</p>
        <ProductSearch value={product} onPick={setProduct} />
        <WaitFields
          unit={product?.unit ?? ""}
          quantity={quantity}
          docs={docs}
          onQuantity={setQuantity}
          onDocs={setDocs}
        />
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy || !product}>
            {busy ? d.saving : d.waitSave}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// Экран дня: товар пришёл или закупа не будет, а клиент об этом ещё не знает.
export function ArrivedBlock(props: {
  turn: number;
  canWrite: boolean;
  onOpen: (orderId: number) => void;
  onChanged: () => void;
}) {
  const { rows, error, retry } = useWaits("", props.turn);
  const news = (rows ?? []).filter(hasNews);
  if (news.length === 0 && !error) return null;
  return (
    <section className="day-block">
      <h2>
        {w.news}
        {news.length > 0 && <span className="num">{formatCount(news.length)}</span>}
      </h2>
      {error && <ErrorLine text={error} onRetry={retry} />}
      {news.map((row) => (
        <WaitCard key={row.id} row={row} {...props} />
      ))}
    </section>
  );
}
