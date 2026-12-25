import { useEffect, useState } from "react";
import { Copy, Pencil, Plus } from "lucide-react";
import { getJson, postJson } from "../api";
import { expectedText } from "../deals";
import { nameText } from "../dialogName";
import { DOT, cleanNumber, formatDate, formatMoment } from "../format";
import { problemText, useAgain, useList } from "../hooks";
import { loadOrdersSetup, money, onecDebts, owesMore, payLeft } from "../orders";
import { t } from "../strings";
import type { ClientOrders, Order, OrderList, OrderRow, OrdersSetup } from "../types";
import { ErrorLine, KeptOption, MoneyInput, Reading } from "../ui";
import { StageMark } from "./Orders";
import { ClientWaits } from "./Waits";

const API = "/api/v1/orders";
const o = t.orders;

function OrderLines({ rows, onOpen }: { rows: OrderRow[]; onOpen: (id: number) => void }) {
  if (rows.length === 0) return null;
  return (
    <ul className="merges">
      {rows.map((row) => (
        <li key={row.id}>
          <span>
            <b>{o.title(row.id)}</b>
            <StageMark stage={row.stage} deferral={row.deferral_days} />
            <small>
              {[
                money(row.total),
                payLeft(row) && o.payLeft(payLeft(row)),
                row.owner,
                formatMoment(row.created_at),
              ]
                .filter(Boolean)
                .join(DOT)}
            </small>
          </span>
          <button className="link" type="button" onClick={() => onOpen(row.id)}>
            {t.open}
          </button>
        </li>
      ))}
    </ul>
  );
}

// Все заказы клиента, страницами: раскрывает «Показать ещё» под последними.
function AllOrders(props: { clientId: number; last: OrderRow[]; onOpen: (id: number) => void }) {
  const list = useList<OrderRow, OrderList>(
    (offset) => getJson<OrderList>(`${API}/list`, { client_id: props.clientId, offset }),
    String(props.clientId),
  );
  return (
    <>
      <OrderLines rows={list.data ? list.items : props.last} onOpen={props.onOpen} />
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {!list.error && (!list.data || list.items.length < list.data.total) && (
        <button className="ghost more" type="button" disabled={list.busy} onClick={list.more}>
          {list.busy ? t.loading : t.more}
        </button>
      )}
    </>
  );
}

// Последние заказы клиента. Карточка показывала 5 и молчала об остальных: у постоянного клиента
// их сотни, и за прошлым заказом шли в «Заказы» искать его имя (T62, круг 66).
function ClientOrderList(props: {
  clientId: number;
  last: OrderRow[];
  total: number;
  onOpen: (id: number) => void;
}) {
  const { last, total, onOpen } = props;
  const [all, setAll] = useState(false);
  if (total <= last.length) return <OrderLines rows={last} onOpen={onOpen} />;
  return (
    <>
      <p className="muted num">{o.count(total)}</p>
      {all ? (
        <AllOrders clientId={props.clientId} last={last} onOpen={onOpen} />
      ) : (
        <>
          <OrderLines rows={last} onOpen={onOpen} />
          <button className="ghost more" type="button" onClick={() => setAll(true)}>
            {t.more}
          </button>
        </>
      )}
    </>
  );
}

// Новый заказ клиента: пустой или повтор прошлого. Готовый черновик открывает onOpen.
function useNewOrder(clientId: number, onOpen: (orderId: number) => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function create(repeatOf?: number) {
    setBusy(true);
    setError("");
    try {
      const order = await postJson<Order>(API, { client_id: clientId, repeat_of: repeatOf });
      onOpen(order.id);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, create };
}

// Условия клиента и их правка: одна и та же строка в карточке клиента и в сделке, которая их ждёт.
function TermsBlock(props: {
  clientId: number;
  data: ClientOrders;
  onDone: (data: ClientOrders) => void;
  // «Отмена» перечитывает условия: их мог изменить кто-то другой (D-236).
  onCancel: () => void;
}) {
  const { data } = props;
  const { terms } = data;
  const [setup, setSetup] = useState<OrdersSetup | null>(null);
  const [error, setError] = useState("");

  async function edit() {
    setError("");
    try {
      setSetup(await loadOrdersSetup());
    } catch (problem) {
      setError(problemText(problem));
    }
  }

  if (setup) {
    return (
      <TermsForm
        clientId={props.clientId}
        setup={setup}
        data={data}
        onDone={(next) => {
          setSetup(null);
          if (next) props.onDone(next);
          else props.onCancel();
        }}
      />
    );
  }
  return (
    <>
      <div className="order-terms">
        <span>
          <b>{o.terms}</b>
          <small>
            {terms
              ? `${o.termsLine(terms.price_type, terms.deferral_days, money(terms.credit_limit))}\u00a0· ${o.termsDocs}: ${t.termsDocs[terms.docs]}`
              : o.noTerms}
          </small>
          {terms?.updated_by && (
            <small>{o.termsBy(terms.updated_by, formatMoment(terms.updated_at))}</small>
          )}
        </span>
        {data.can_terms && (
          <button className="link with-icon" type="button" onClick={() => void edit()}>
            <Pencil aria-hidden="true" />
            {terms ? o.termsEdit : o.termsSet}
          </button>
        )}
      </div>
      {error && <ErrorLine text={error} />}
    </>
  );
}

// Сделка ждёт условий клиента: РОП задаёт их под этапом, и сделка идёт дальше (D-256).
export function DealTerms(props: { clientId: number; turn: number; onDone: () => void }) {
  const [data, setData] = useState<ClientOrders | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let active = true;
    getJson<ClientOrders>(`${API}/clients/${props.clientId}`)
      .then((summary) => active && setData(summary))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.clientId, props.turn, again]);

  if (!data) return <Reading error={error} onRetry={retry} />;
  return (
    <TermsBlock clientId={props.clientId} data={data} onDone={props.onDone} onCancel={retry} />
  );
}

// Заказы в сделке (T62, круг 73). Цель сделки — заказ, а создать его можно было только из карточки
// клиента: сделка о заказах молчала. Условия, долг и весь список остаются в карточке.
export function DealOrders(props: {
  clientId: number;
  // Растёт, когда закрыли окно поверх: список читается заново, прежний стоит до ответа.
  turn: number;
  // Закрытая сделка показывает заказы, но новый не предлагает.
  open: boolean;
  onOpen: (orderId: number) => void;
}) {
  const [data, setData] = useState<ClientOrders | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const made = useNewOrder(props.clientId, props.onOpen);

  useEffect(() => {
    let active = true;
    getJson<ClientOrders>(`${API}/clients/${props.clientId}`)
      .then((summary) => active && setData(summary))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.clientId, props.turn, again]);

  return (
    <section className="card-part">
      <h3>{o.inCard}</h3>
      {!data && <Reading error={error} onRetry={retry} />}
      {data && data.orders.length === 0 && <p className="muted">{o.noneInDeal}</p>}
      {data && <OrderLines rows={data.orders} onOpen={props.onOpen} />}
      {data && data.orders_total > data.orders.length && (
        <p className="muted num">{o.moreInCard(data.orders_total)}</p>
      )}
      {data?.can_order && props.open && (
        <div className="deal-ends">
          <button
            className="link with-icon"
            type="button"
            disabled={made.busy}
            onClick={() => void made.create()}
          >
            <Plus aria-hidden="true" />
            {o.newOrder}
          </button>
        </div>
      )}
      {made.error && <ErrorLine text={made.error} />}
    </section>
  );
}

// Заказы в карточке клиента: условия, долг, последние заказы, новый заказ и повтор.
export default function OrdersPart(props: {
  clientId: number;
  turn: number;
  onOpen: (orderId: number) => void;
}) {
  const [data, setData] = useState<ClientOrders | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const made = useNewOrder(props.clientId, props.onOpen);

  useEffect(() => {
    let active = true;
    getJson<ClientOrders>(`${API}/clients/${props.clientId}`)
      .then((summary) => active && setData(summary))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.clientId, props.turn, again]);

  if (!data) {
    return (
      <section className="card-part">
        <h3>{o.inCard}</h3>
        <Reading error={error} onRetry={retry} />
      </section>
    );
  }
  const last = data.orders.find((row) => row.stage !== "cancelled");
  const inOnec = onecDebts(data);
  return (
    <section className="card-part orders-part">
      <h3>{o.inCard}</h3>
      <TermsBlock clientId={props.clientId} data={data} onDone={setData} onCancel={retry} />
      {data.value && (
        <p className="order-debt">
          <span>
            {o.yearSum}: <b className="num">{money(data.value.sum)}</b>
          </span>
          {data.value.grade && <span className="badge">{o.grades[data.value.grade]}</span>}
          <span>{o.buysSince(formatDate(data.value.since))}</span>
        </p>
      )}
      {data.rhythm && (
        <p className="order-debt">
          <span>
            {o.rhythmLine(data.rhythm.interval_days, expectedText(data.rhythm.expected_on))}
          </span>
          <span className={data.rhythm.status === "active" ? "badge" : "badge status-refused"}>
            {t.rhythmStatus[data.rhythm.status]}
          </span>
          {data.rhythm.status !== "active" && (
            <span className="num">
              {t.rhythm.days(data.rhythm.days, data.rhythm.threshold_days)}
            </span>
          )}
        </p>
      )}
      <p className="order-debt">
        <span>
          {o.debt}: <b className="num">{money(data.debt)}</b>
        </span>
        {data.free_limit !== null && (
          <span>
            {o.freeLimit}: <b className="num">{money(data.free_limit)}</b>
          </span>
        )}
        {data.overdue_orders > 0 && (
          <span className="badge status-refused">
            {o.overdue(data.overdue_orders, money(data.overdue))}
          </span>
        )}
      </p>
      {/* Пояснение стояло в подсказке мыши: на телефоне его не было (T62). */}
      {(data.free_limit !== null || Number(data.debt) > 0) && (
        <p className="form-hint">
          {data.free_limit === null ? o.debtHint : `${o.debtHint} ${o.freeLimitHint}`}
        </p>
      )}
      {inOnec.length > 0 && (
        <p className="order-debt">
          {inOnec.map((row) => (
            <span key={row.label}>
              {row.label}: <b className="num">{row.sum}</b>
            </span>
          ))}
          {data.onec_debt_at && (
            <span className="muted num">{o.onecDebtAt(formatMoment(data.onec_debt_at))}</span>
          )}
        </p>
      )}
      {owesMore(data) && (
        <p className="form-hint">
          {data.free_limit === null ? o.onecDebtMore : `${o.onecDebtMore} ${o.onecDebtLimit}`}
        </p>
      )}
      {/* Кнопки стоят над списком: раскрытый список на сотни заказов не уводит их вниз. */}
      {data.can_order && (
        <div className="deal-ends">
          <button
            className="link with-icon"
            type="button"
            disabled={made.busy}
            onClick={() => void made.create()}
          >
            <Plus aria-hidden="true" />
            {o.newOrder}
          </button>
          {last && (
            <button
              className="link with-icon"
              type="button"
              disabled={made.busy}
              onClick={() => void made.create(last.id)}
            >
              <Copy aria-hidden="true" />
              {o.repeatLast}
            </button>
          )}
        </div>
      )}
      {/* Отказ стоит у кнопки: под списком на 50 заказов её уже не видно (T62, круг 71). */}
      {(made.error || error) && <ErrorLine text={made.error || error} />}
      {data.can_order && (
        <ClientWaits
          clientId={props.clientId}
          client={nameText(data.client_name)}
          turn={props.turn}
          onOpen={props.onOpen}
        />
      )}
      <ClientOrderList
        clientId={props.clientId}
        last={data.orders}
        total={data.orders_total}
        onOpen={props.onOpen}
      />
    </section>
  );
}

// Условия клиента: тип цены, отсрочка, кредитный лимит, документы. Меняет РОП или директор.
function TermsForm(props: {
  clientId: number;
  setup: OrdersSetup;
  data: ClientOrders;
  onDone: (data: ClientOrders | null) => void;
}) {
  const terms = props.data.terms;
  const [priceType, setPriceType] = useState(terms?.price_type_id ?? null);
  const [days, setDays] = useState(String(terms?.deferral_days ?? 0));
  const [limit, setLimit] = useState(terms ? terms.credit_limit.replace(/\.00$/, "") : "0");
  const [docs, setDocs] = useState(terms?.docs ?? "on_request");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    setBusy(true);
    setError("");
    try {
      const body = {
        price_type_id: priceType,
        deferral_days: Number.parseInt(days || "0", 10),
        credit_limit: cleanNumber(limit) || "0",
        docs,
      };
      const path = `${API}/clients/${props.clientId}/terms`;
      const next = await postJson<ClientOrders>(path, body, terms?.updated_at ?? null);
      props.onDone(next);
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <div className="form order-terms-form">
      {/* Заголовок остаётся и в правке: «эти условия» в подсказке названы (T62). */}
      <div className="order-terms">
        <span>
          <b>{o.terms}</b>
          <small>{o.termsHint}</small>
        </span>
      </div>
      <label className="field">
        <span>{o.priceType}</span>
        <select
          value={priceType ?? ""}
          onChange={(event) => setPriceType(event.target.value ? Number(event.target.value) : null)}
        >
          <option value="">{o.noPriceType}</option>
          <KeptOption value={priceType} among={props.setup.price_types} name={terms?.price_type} />
          {props.setup.price_types.map((row) => (
            <option key={row.id} value={row.id}>
              {row.name}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>{o.deferral}</span>
        <input
          className="num"
          inputMode="numeric"
          value={days}
          onChange={(event) => setDays(event.target.value.replace(/\D/g, ""))}
        />
        <small>{o.deferralHint}</small>
      </label>
      <label className="field">
        <span>{o.creditLimit}</span>
        <MoneyInput value={limit} onChange={setLimit} />
        <small>{o.creditLimitHint}</small>
      </label>
      <label className="field">
        <span>{o.termsDocs}</span>
        <select value={docs} onChange={(event) => setDocs(event.target.value)}>
          {Object.entries(t.termsDocs).map(([code, label]) => (
            <option key={code} value={code}>
              {label}
            </option>
          ))}
        </select>
      </label>
      {error && <ErrorLine text={error} />}
      <div className="actions">
        <button className="ghost" type="button" disabled={busy} onClick={() => props.onDone(null)}>
          {t.cancel}
        </button>
        <button className="primary compact" type="button" disabled={busy} onClick={save}>
          {t.save}
        </button>
      </div>
    </div>
  );
}
