import { useCallback, useEffect, useState } from "react";
import { Plus, Search, Settings } from "lucide-react";
import { getJson, postJson } from "../api";
import type { Me } from "../api";
import { DOT, formatCount, formatDate, formatMoment } from "../format";
import { problemText, useAgain, useDebounced, useList, usePulse, useSize } from "../hooks";
import { useViews, useStartView } from "../nav";
import type { ViewItem } from "../nav";
import {
  emptyOrders,
  loadOrdersSetup,
  money,
  OPEN_STAGES,
  payLate,
  leftMark,
  payNothing,
  resetOrdersSetup,
  seesSums,
  stepsOf,
  stepState,
  shipDay,
  shipLate,
  shipPlace,
} from "../orders";
import { canWrite } from "../rights";
import { t } from "../strings";
import type { Order, OrderCounts, OrderList, OrderRow, OrdersSetup } from "../types";
import { nameText } from "../dialogName";
import { useKept } from "../place";
import {
  Empty,
  ErrorLine,
  ListMore,
  Modal,
  MoreButton,
  NoteLine,
  Reading,
  SectionHead,
  StageBoard,
} from "../ui";
import ClientPick from "./ClientPick";
import OrderWindow from "./OrderWindow";
import { WaitsTab } from "./Waits";

const API = "/api/v1/orders";
const o = t.orders;
type Tab = "attention" | "mine" | "waiting" | "list" | "board";
// Поводы, которые говорят о проблеме: красная метка.
const ALARMS = [
  ...["overdue", "ship_late", "reserve_released", "returned", "missing", "onec_failed"],
  ...["refund", "drop_waybill", "fix_waybill", "box_waits"],
];

// Отметки заказа: поводы, резерв, срок оплаты, возврат от РОП.
// Повод уже назвал беду — отметка о ней же второй раз не нужна.
export function OrderMarks({ row }: { row: OrderRow }) {
  const { reasons } = row;
  // Товар едет или уже пришёл: красная «Товара нет на складе» говорила о вчерашнем (T62, круг 74).
  const moving = row.supply === "ordered" || row.supply === "came" ? row.supply : null;
  const late = payLate(row);
  return (
    <span className="deal-marks">
      {reasons.map((reason) => (
        <span
          key={reason}
          className={`badge ${ALARMS.includes(reason) && !(moving && reason === "missing") ? "status-refused" : "status-active"}`}
        >
          {moving && reason === "missing" ? o.supply[moving] : t.orderAttention[reason]}
        </span>
      ))}
      {row.returned && !reasons.includes("returned") && (
        <span className="badge status-refused">{o.returned}</span>
      )}
      {row.refund_asked && !reasons.includes("refund") && (
        <span className="badge status-refused">{o.refundMark}</span>
      )}
      {row.missing > 0 && !reasons.includes("missing") && (
        <span className={`badge ${moving ? "status-active" : "status-refused"}`}>
          {moving ? o.supply[moving] : o.missingCount(row.missing)}
        </span>
      )}
      {/* У отменённого заказа о коробке говорит повод «Разберите коробку». */}
      {row.old_box && row.stage !== "cancelled" && (
        <span className="badge status-refused">{o.box.mark}</span>
      )}
      {row.packed && !row.shipped && <span className="badge stage-closed">{o.packedMark}</span>}
      {row.reserve_released && !reasons.includes("reserve_released") && (
        <span className="badge status-refused">{o.reserveReleased}</span>
      )}
      {leftMark(row) && <span className="badge num">{leftMark(row)}</span>}
      {/* Склад сумм не видит, значит, и о возврате не знает: срок оплаты ему не говорим. */}
      {row.due_on && row.total !== null && row.stage === "payment" && !payNothing(row) && (
        <span className={late ? "badge status-refused num" : "badge num"}>
          {o.dueOn(formatDate(row.due_on))}
        </span>
      )}
      {shipDay(row) && (
        <span className={shipLate(row) ? "badge status-refused num" : "badge num"}>
          {shipDay(row, true)}
        </span>
      )}
    </span>
  );
}

// Капсула этапа и тонкая полоса этапов под ней: сколько шагов заказ прошёл.
export function StageMark({ stage, deferral }: { stage: string; deferral: number }) {
  const steps = stepsOf({ deferral_days: deferral });
  return (
    <span className="stage-mark">
      <span className={`badge stage-${stage}`}>{t.orderStages[stage] ?? stage}</span>
      {stage !== "cancelled" && (
        <span className="stage-strip" data-stage={stage} aria-hidden="true">
          {steps.map((step) => (
            <i key={step} data-state={stepState(steps, stage, step)} />
          ))}
        </span>
      )}
    </span>
  );
}

// Карточка заказа в воронке и в списке «Ждут вас».
// На доске этапов этап назван столбцом: метка в карточке его повторяла бы.
export function OrderCard(props: { row: OrderRow; onOpen: () => void; staged?: boolean }) {
  const { row, onOpen } = props;
  return (
    <button className="deal-card order-card" type="button" onClick={onOpen}>
      <span className="order-card-top">
        <b>{nameText(row.client_name)}</b>
        <span className="num">{o.title(row.id)}</span>
      </span>
      {!props.staged && <StageMark stage={row.stage} deferral={row.deferral_days} />}
      <small>
        {[
          row.total !== null ? money(row.total) : "",
          row.owner,
          o.stageSince(formatMoment(row.stage_at)),
        ]
          .filter(Boolean)
          .join(DOT)}
      </small>
      {shipPlace(row) && <small>{shipPlace(row)}</small>}
      <OrderMarks row={row} />
    </button>
  );
}

function Rows({ items, onOpen }: { items: OrderRow[]; onOpen: (id: number) => void }) {
  return (
    <div className={seesSums(items) ? "rows orders" : "rows orders no-sum"}>
      <div className="rows-head" aria-hidden="true">
        <span>{o.columns.number}</span>
        <span>{o.columns.client}</span>
        <span>{o.columns.stage}</span>
        <span className="cell-price">{o.columns.total}</span>
        <span>{o.columns.manager}</span>
        <span>{o.columns.date}</span>
      </div>
      {items.map((row) => (
        <button className="row" type="button" key={row.id} onClick={() => onOpen(row.id)}>
          <span className="num">{row.id}</span>
          <span>
            <b>{nameText(row.client_name)}</b>
            <OrderMarks row={row} />
            {row.waybill && <small className="num">{t.payments.waybill(row.waybill)}</small>}
            {row.bill && <small className="num">{t.payments.bill(row.bill)}</small>}
            {/* Номер заказа на телефоне и в узкой рабочей области: столбца «№» там нет. */}
            <small className="row-number num">
              {o.title(row.id)}
              {DOT}
              {formatMoment(row.created_at)}
            </small>
          </span>
          <span>
            <StageMark stage={row.stage} deferral={row.deferral_days} />
          </span>
          <span className="num cell-price">{row.total !== null && money(row.total)}</span>
          <span>{row.owner}</span>
          <span className="num">{formatMoment(row.created_at)}</span>
        </button>
      ))}
    </div>
  );
}

// Список заказов. mine: представление «Мои заказы».
function ListTab(props: {
  mine: boolean;
  canAdd: boolean;
  turn: number;
  onOpen: (id: number) => void;
}) {
  const [text, setText] = useKept("orders.text", "");
  const query = useDebounced(text.trim());
  const [stage, setStage] = useKept("orders.stage", "");
  const mine = props.mine;
  const list = useList<OrderRow, OrderList>(
    (offset) => getJson<OrderList>(`${API}/list`, { q: query, stage, mine, offset }),
    `${query}|${stage}|${mine}`,
    props.turn,
  );
  const counts = list.data?.counts ?? {};
  return (
    <>
      <div className="toolbar">
        <label className="search">
          <Search aria-hidden="true" />
          <input
            type="search"
            value={text}
            placeholder={o.searchPlaceholder}
            aria-label={o.searchLabel}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        <select
          aria-label={o.columns.stage}
          value={stage}
          onChange={(event) => setStage(event.target.value)}
        >
          <option value="">{o.allStages}</option>
          {Object.entries(t.orderStages).map(([code, label]) => (
            <option key={code} value={code}>
              {label}
              {counts[code] ? `\u00a0· ${formatCount(counts[code].count)}` : ""}
            </option>
          ))}
        </select>
        {list.data && <span className="count num">{o.count(list.data.total)}</span>}
      </div>
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {!list.data && !list.error && <p className="muted loading">{t.loading}</p>}
      {list.data && list.items.length === 0 && (
        <Empty {...emptyOrders(Boolean(query || stage), props.canAdd)} />
      )}
      {list.items.length > 0 && <Rows items={list.items} onOpen={props.onOpen} />}
      {list.data && list.items.length < list.data.total && (
        <MoreButton busy={list.busy} failed={list.failed} onMore={list.more} />
      )}
    </>
  );
}

function BoardTab(props: { turn: number; onOpen: (id: number) => void }) {
  const [columns, setColumns] = useState<Record<string, OrderList> | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [size, more] = useSize("");

  useEffect(() => {
    let active = true;
    Promise.all(
      OPEN_STAGES.map((stage) => getJson<OrderList>(`${API}/list`, { stage, limit: size })),
    )
      .then((pages) => {
        if (!active) return;
        setColumns(Object.fromEntries(OPEN_STAGES.map((stage, at) => [stage, pages[at]])));
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.turn, size, again]);

  if (!columns) return <Reading error={error} onRetry={retry} />;
  return (
    <>
      {error && <ErrorLine text={error} onRetry={retry} />}
      <StageBoard
        label={o.columns.stage}
        columns={OPEN_STAGES.map((stage) => {
          const page = columns[stage];
          const sum = page.counts[stage]?.sum ?? null;
          return {
            key: stage,
            title: t.orderStages[stage],
            total: page.total,
            note: sum !== null && page.total > 0 ? money(sum) : undefined,
            body:
              page.items.length === 0 ? (
                <p className="muted">{o.stageEmpty}</p>
              ) : (
                <>
                  {page.items.map((row) => (
                    <OrderCard key={row.id} row={row} staged onOpen={() => props.onOpen(row.id)} />
                  ))}
                  <ListMore
                    shown={page.items.length}
                    total={page.total}
                    size={size}
                    onMore={more}
                    error={error}
                    onRetry={retry}
                  />
                </>
              ),
          };
        })}
      />
    </>
  );
}

function AttentionTab(props: { turn: number; onOpen: (id: number) => void }) {
  const [rows, setRows] = useState<OrderRow[] | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let active = true;
    getJson<OrderRow[]>(`${API}/attention`)
      .then((data) => {
        if (active) {
          setRows(data);
          setError("");
        }
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.turn, again]);

  if (!rows) return <Reading error={error} onRetry={retry} />;
  return (
    <>
      {error && <ErrorLine text={error} onRetry={retry} />}
      {rows.length === 0 && <Empty title={o.attentionEmpty} hint={o.attentionHint} />}
      {rows.length > 0 && (
        <div className="order-attention">
          {rows.map((row) => (
            <OrderCard key={row.id} row={row} onOpen={() => props.onOpen(row.id)} />
          ))}
        </div>
      )}
    </>
  );
}

// Настройки заказов. «Склад работает в CRM» (S65, D-148): РОП, директор, владелец платформы.
// Режим накладной в 1С (A-022): черновик или CRM проводит — бухгалтерия.
function OrderSettings(props: { setup: OrdersSetup; onClose: () => void; onChanged: () => void }) {
  const { setup } = props;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  async function change(path: string, body: object) {
    setBusy(true);
    setError("");
    setNote("");
    try {
      await postJson(`${API}/settings/${path}`, body);
      setNote(o.warehouseSaved);
      props.onChanged();
    } catch (problem) {
      setError(problemText(problem));
    }
    setBusy(false);
  }

  return (
    <Modal title={o.settings} onClose={props.onClose}>
      <div className="form card-form">
        {setup.can_settings && (
          <>
            <label className="toggle">
              <input
                type="checkbox"
                checked={setup.warehouse_active}
                disabled={busy}
                onChange={(event) =>
                  void change("warehouse", { warehouse_active: event.target.checked })
                }
              />
              {o.warehouse}
            </label>
            <p className="form-hint">{setup.warehouse_active ? o.warehouseOn : o.warehouseOff}</p>
          </>
        )}
        {setup.can_onec_post && (
          <>
            <label className="toggle">
              <input
                type="checkbox"
                checked={setup.onec_post}
                disabled={busy}
                onChange={(event) => void change("onec-post", { onec_post: event.target.checked })}
              />
              {o.onecPost}
            </label>
            <p className="form-hint">{setup.onec_post ? o.onecPostOn : o.onecPostOff}</p>
          </>
        )}
        {error && <ErrorLine text={error} />}
        <NoteLine note={note ? { ok: true, text: note } : null} />
      </div>
    </Modal>
  );
}

// Раздел «Заказы»: «Ждут вас», все заказы, воронка 2 по этапам.
export default function Orders({ me }: { me: Me }) {
  const [setup, setSetup] = useState<OrdersSetup | null>(null);
  const [tab, setTab] = useStartView<Tab>("attention");
  const [open, setOpen] = useState<number | null>(null);
  const [picking, setPicking] = useState(false);
  const [settings, setSettings] = useState(false);
  const [turn, setTurn] = useState(0);
  const [counts, setCounts] = useState<OrderCounts | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  usePulse(() => setTurn((value) => value + 1));
  const pick = useCallback((key: string) => setTab(key as Tab), [setTab]);

  // Числа представлений обновляются после каждого изменения заказа.
  useEffect(() => {
    let active = true;
    getJson<OrderCounts>(`${API}/counts`)
      .then((data) => active && setCounts(data))
      .catch(() => active && setCounts(null));
    return () => {
      active = false;
    };
  }, [turn]);

  const views: ViewItem[] | null = setup && [
    {
      key: "attention",
      label: o.tabs.attention,
      count: counts?.attention ?? null,
      alarm: true,
    },
    ...(setup.can_all && setup.can_work
      ? [{ key: "mine", label: o.tabs.mine, count: counts?.mine ?? null }]
      : []),
    ...(setup.can_work
      ? [{ key: "waiting", label: o.tabs.waiting, count: counts?.waiting ?? null }]
      : []),
    { key: "list", label: o.tabs.list, count: counts?.all ?? null },
    { key: "board", label: o.tabs.board },
  ];
  useViews(views, tab, pick);

  const [setupTurn, setSetupTurn] = useState(0);
  useEffect(() => {
    let active = true;
    loadOrdersSetup()
      .then((data) => active && setSetup(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [setupTurn, again]);

  async function create(clientId: number) {
    setPicking(false);
    try {
      const order = await postJson<Order>(API, { client_id: clientId });
      setOpen(order.id);
      setTurn((value) => value + 1);
    } catch (problem) {
      setError(problemText(problem));
    }
  }

  return (
    <>
      <SectionHead hint={tab === "waiting" ? t.waits.hint : o.hint}>
        {(setup?.can_settings || setup?.can_onec_post) && (
          <button
            className={`ghost compact with-icon tight${setup.can_work ? "" : " slim"}`}
            type="button"
            title={o.settings}
            onClick={() => setSettings(true)}
          >
            <Settings aria-hidden="true" />
            <span>{o.settings}</span>
          </button>
        )}
        {setup?.can_work && (
          <button className="primary compact" type="button" onClick={() => setPicking(true)}>
            <Plus aria-hidden="true" />
            {o.newOrder}
          </button>
        )}
      </SectionHead>
      {!setup && <Reading error={error} onRetry={retry} />}
      {setup && error && <ErrorLine text={error} />}
      {setup && (
        <>
          <div className="tab-body">
            {tab === "attention" && <AttentionTab turn={turn} onOpen={setOpen} />}
            {tab === "waiting" && setup.can_work && (
              <WaitsTab
                turn={turn}
                canWrite={canWrite(me)}
                onOpen={setOpen}
                onChanged={() => setTurn((value) => value + 1)}
              />
            )}
            {(tab === "list" || tab === "mine") && (
              <ListTab
                key={tab}
                mine={tab === "mine"}
                canAdd={setup.can_work}
                turn={turn}
                onOpen={setOpen}
              />
            )}
            {tab === "board" && <BoardTab turn={turn} onOpen={setOpen} />}
          </div>
        </>
      )}
      {settings && setup && (
        <OrderSettings
          setup={setup}
          onClose={() => setSettings(false)}
          onChanged={() => {
            resetOrdersSetup();
            setSetupTurn((value) => value + 1);
            setTurn((value) => value + 1);
          }}
        />
      )}
      {picking && <ClientPick onPick={(id) => void create(id)} onClose={() => setPicking(false)} />}
      {open !== null && (
        <OrderWindow
          key={open}
          me={me}
          orderId={open}
          onOpen={(id) => {
            setOpen(id);
            setTurn((value) => value + 1);
          }}
          onClose={() => {
            setOpen(null);
            setTurn((value) => value + 1);
          }}
        />
      )}
    </>
  );
}
