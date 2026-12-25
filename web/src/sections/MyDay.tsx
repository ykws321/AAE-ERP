import { useContext, useEffect, useState } from "react";
import { Plus, UserRound } from "lucide-react";
import { getJson, postJson } from "../api";
import type { Me } from "../api";
import { actStatus } from "../acts";
import { troublePlace, troubleText } from "../backups";
import { DOT, formatCount, formatMoment } from "../format";
import {
  agreedText,
  expectedText,
  needsOutcome,
  needsSample,
  talkedText,
  taskText,
} from "../deals";
import {
  problemText,
  refusal,
  usePhone,
  usePulse,
  useSize,
  useActsMoved,
  useClaimsMoved,
} from "../hooks";
import { dayViews, nothingToday, quietLists } from "../dayViews";
import { OpenClient, OpenSection, useViews, useStartView } from "../nav";
import { t } from "../strings";
import type { ChatAlerts, Day, OrderRow, RoleDay, TaskItem } from "../types";
import { nameText } from "../dialogName";
import { useKept } from "../place";
import { canWrite } from "../rights";
import { offerUndo } from "../undo";
import {
  Empty,
  ErrorLine,
  FaultLine,
  ListMore,
  Modal,
  OnecLate,
  SectionHead,
  SectionLink,
} from "../ui";
import type { Fault } from "../ui";
import ActPart from "./ActPart";
import { ClaimWindow } from "./Claims";
import DealWindow from "./DealWindow";
import { AskBlock, BuyBlock, PurchaseBlock, SupplyBlock } from "./Demand";
import { FreeLeads } from "./FreeLeads";
import { DealCard, ScopeSwitch } from "./Funnel";
import LeadForm from "./LeadForm";
import { OrderCard } from "./Orders";
import OrderWindow from "./OrderWindow";
import { DayBlocks, DayTiles } from "./RoleDay";
import ClientName from "./ClientName";
import { ArrivedBlock } from "./Waits";
import WriteButton from "./WriteButton";

// Главный экран роли. Отдел продаж: просроченные задачи, задачи на сегодня, новые лиды,
// сделки без задачи. Директор и бухгалтер: деньги, согласования, обмен с 1С (S47).
// Заказов на экране дня — не больше 8. Остальные — в разделе «Заказы», вид «Ждут вас».
const ORDERS_SHOWN = 8;

export default function MyDay({ me }: { me: Me }) {
  const openSection = useContext(OpenSection);
  const canAll = me.actions.includes("deals.all");
  const [scope, setScope] = useKept("day.scope", "mine");
  const [day, setDay] = useState<Day | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const [turn, setTurn] = useState(0);
  // Сделку отдали менеджеру, который не видит переписку: строка стоит и после последней сделки.
  const [blind, setBlind] = useState("");
  // Задача не закрылась: отказ стоит в её строке. «Повторить» читает день, а не закрывает задачу.
  const [undone, setUndone] = useState<Fault>(null);
  const reload = () => {
    setUndone(null);
    setError("");
    setTurn((value) => value + 1);
  };
  useClaimsMoved(reload);
  useActsMoved(reload);
  // Сам экран не гасит отказ у задачи: его убирает человек.
  usePulse(() => setTurn((value) => value + 1));
  // Номера на паузе по сигналу риска видит тот, кто ведёт номера.
  const seesNumbers = me.actions.includes("chat.numbers");
  const [alerts, setAlerts] = useState<ChatAlerts>({ items: [] });
  // Заказы, которые ждут этого сотрудника: решение, документ, оплата, отгрузка.
  const seesOrders = me.menu.includes("orders");
  const [waitingOrders, setOrders] = useState<OrderRow[] | null>(null);
  const [ordersError, setOrdersError] = useState("");
  const orders = waitingOrders ?? [];
  const [order, setOrder] = useState<number | null>(null);
  const [actsOf, setActsOf] = useState<NonNullable<RoleDay["acts"]>[number] | null>(null);
  const openClient = useContext(OpenClient);
  const [claim, setClaim] = useState<number | null>(null);
  // Блоки роли (S46): диалоги без ответа, нагрузка, согласования, агент, закуп.
  const [role, setRole] = useState<RoleDay | null>(null);
  const [roleError, setRoleError] = useState("");

  useEffect(() => {
    let active = true;
    getJson<RoleDay>("/api/v1/today")
      .then((data) => {
        if (active) {
          setRole(data);
          setRoleError("");
        }
      })
      .catch((problem) => {
        if (active) setRoleError(problemText(problem));
      });
    return () => {
      active = false;
    };
  }, [turn]);

  useEffect(() => {
    if (!seesOrders) return;
    let active = true;
    getJson<OrderRow[]>("/api/v1/orders/attention")
      .then((rows) => {
        if (!active) return;
        setOrders(rows);
        setOrdersError("");
      })
      // Заказы — главное дело бухгалтера. Без строки об ошибке день выглядел пустым (T62).
      .catch((problem) => active && setOrdersError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [seesOrders, turn]);

  useEffect(() => {
    if (!seesNumbers) return;
    let active = true;
    getJson<ChatAlerts>("/api/v1/chat/alerts")
      .then((data) => {
        if (active) setAlerts(data);
      })
      .catch(() => {
        // Строка о паузе — подсказка. Ошибка её чтения не закрывает «Мой день».
      });
    return () => {
      active = false;
    };
  }, [seesNumbers, turn]);

  // Списки сделок и задач — у отдела продаж. Флаг даёт сервер вместе с блоками роли.
  const sales = role?.sales ?? false;
  // Экран директора — числа компании, у остальных числа на телефоне стоят после дел.
  const money = !sales && !!role?.funnel;
  const [size, more] = useSize(scope);
  useEffect(() => {
    if (!sales) return;
    let active = true;
    getJson<Day>("/api/v1/deals/my-day", { scope, limit: size })
      .then((data) => {
        if (active) {
          setDay(data);
          setError("");
        }
      })
      .catch((problem) => {
        if (active) setError(problemText(problem));
      });
    return () => {
      active = false;
    };
  }, [scope, size, turn, sales]);

  async function finish(task: TaskItem) {
    setBusy(true);
    setUndone(null);
    try {
      const url = `/api/v1/deals/tasks/${task.id}`;
      await postJson(`${url}/done`);
      const text = t.undo.task(nameText(task.client), taskText(task));
      offerUndo(text, () => postJson(`${url}/reopen`), reload);
      reload();
    } catch (problem) {
      setUndone(refusal(String(task.id), problem));
    } finally {
      setBusy(false);
    }
  }

  // Список дня длиннее, чем пришло: «Показать ещё» под ним. Число в заголовке — полное (T62).
  const rest = (list: keyof Day["totals"]) =>
    day && (
      <ListMore
        {...{ size, error }}
        shown={day[list].length}
        total={day.totals[list]}
        onMore={more}
        onRetry={reload}
      />
    );

  // Клиенты по ритму: кто должен заказать и кто под риском. Имя открывает карточку.
  function clients(title: string, list: "risk" | "due") {
    const rows = day?.[list] ?? [];
    if (rows.length === 0) return null;
    return (
      <section className="day-block">
        <h2>
          {title}
          <span className="num">{day && formatCount(day.totals[list])}</span>
        </h2>
        <ul className="task-list">
          {rows.map((row) => (
            <li key={row.client_id}>
              <span>
                <b>
                  <ClientName id={row.client_id} name={row.client} />
                </b>
                <small className="num">
                  {[
                    row.agreed?.on ? agreedText(row.agreed) : "",
                    row.status === "active"
                      ? expectedText(row.expected_on)
                      : t.rhythm.days(row.days, row.threshold_days),
                    scope === "all" ? row.owner : "",
                  ]
                    .filter(Boolean)
                    .join(DOT)}
                </small>
              </span>
              {row.agreed ? (
                <span className="badge">{talkedText(row.agreed)}</span>
              ) : (
                <span className={row.status === "active" ? "badge" : "badge status-refused"}>
                  {t.rhythmStatus[row.status]}
                </span>
              )}
            </li>
          ))}
        </ul>
        {rest(list)}
      </section>
    );
  }

  // Список сделок дня. Чужие — условия клиента утверждает РОП у любого менеджера.
  function deals(list: "terms" | "leads" | "idle", title: string, hint = "", owners = false) {
    const rows = day?.[list] ?? [];
    if (rows.length === 0) return null;
    return (
      <section className="day-block">
        <h2>
          {title}
          <span className="num">{day && formatCount(day.totals[list])}</span>
        </h2>
        {hint && <p className="muted">{hint}</p>}
        {rows.map((deal) => (
          <DealCard
            key={deal.id}
            deal={deal}
            showOwner={owners || scope === "all"}
            onOpen={() => setOpen(deal.id)}
          />
        ))}
        {rest(list)}
      </section>
    );
  }

  function tasks(title: string, list: "overdue" | "today") {
    const rows = day?.[list] ?? [];
    if (rows.length === 0) return null;
    return (
      <section className="day-block">
        <h2>
          {title}
          <span className="num">{day && formatCount(day.totals[list])}</span>
        </h2>
        <ul className="task-list">
          {rows.map((task) => (
            <li key={task.id}>
              <button
                className="task-open"
                type="button"
                onClick={() => (task.claim_id ? setClaim(task.claim_id) : setOpen(task.deal_id))}
              >
                <b>{nameText(task.client)}</b>
                <small className={task.overdue ? "late num" : "num"}>
                  {[taskText(task), formatMoment(task.due_at), scope === "all" ? task.assignee : ""]
                    .filter(Boolean)
                    .join(DOT)}
                </small>
              </button>
              {needsOutcome(task) || needsSample(task) ? (
                <button className="ghost" type="button" onClick={() => setOpen(task.deal_id)}>
                  {needsSample(task) ? t.samples.taskOpen : t.rhythm.record}
                </button>
              ) : (
                <button
                  className="ghost"
                  type="button"
                  disabled={busy}
                  onClick={() => void finish(task)}
                >
                  {t.deals.done}
                </button>
              )}
              <FaultLine fault={undone} at={String(task.id)} onFresh={reload} />
            </li>
          ))}
        </ul>
        {rest(list)}
      </section>
    );
  }

  // Представления дня (T62): всё сразу или 1 вид дел. Вид без дел уходит, экран — на «Весь день».
  const views = dayViews(day, orders.length);
  const [picked, setPicked] = useStartView("all");
  const view = views.some((item) => item.key === picked) ? picked : "all";
  useViews(views, view, setPicked);
  const all = view === "all";
  // Телефон: сначала дела, числа дня под ними — первый экран занят работой, а не нулями.
  const phone = usePhone();
  const shown = (key: string) => all || view === key;
  // Пустые списки — 1 строкой: 4 заголовка со словом «Пусто» занимали весь первый экран.
  const quiet = sales && day ? quietLists(day) : [];
  const failed = roleError || error || ordersError;
  const reading = !role || (sales && !day) || (seesOrders && !waitingOrders);
  const buys = me.role === "purchaser";

  // Директор на телефоне: заказ ждёт его решения и стоит выше денег компании, а не под воронкой.
  const ahead = all && phone && money;
  const waitsMe = shown("orders") && seesOrders && orders.length > 0 && (
    <section className="day-block">
      <h2>
        {t.day.orders}
        <span className="num">{formatCount(orders.length)}</span>
      </h2>
      {orders.slice(0, ORDERS_SHOWN).map((row) => (
        <OrderCard key={row.id} row={row} onOpen={() => setOrder(row.id)} />
      ))}
      {orders.length > ORDERS_SHOWN && (
        <button className="link num day-more" type="button" onClick={() => openSection("orders")}>
          {t.day.ordersMore(orders.length - ORDERS_SHOWN)}
        </button>
      )}
    </section>
  );

  return (
    <>
      <SectionHead>
        {sales && (
          <>
            {canAll && <ScopeSwitch value={scope} onChange={setScope} />}
            <button className="primary compact" type="button" onClick={() => setAdding(true)}>
              <Plus aria-hidden="true" />
              {t.deals.newLead}
            </button>
          </>
        )}
      </SectionHead>
      {/* «Повторить» читает весь день заново, поэтому строка 1. */}
      {failed && <ErrorLine text={failed} onRetry={reload} />}
      {/* Номер без связи молчит: клиенты пишут, а CRM об этом не знает. Он стоит первым (T62). */}
      {alerts.lost?.map((row) => (
        <p key={row.channel_id} className="alert-line num" role="status">
          {t.day.numberLost(row.title, row.kind, formatMoment(row.lost_at))}{" "}
          <SectionLink section="chat" view="numbers" name={t.chat.numbers} />
        </p>
      ))}
      {alerts.items.map((alert) => (
        <p key={alert.channel_id} className="alert-line num" role="status">
          {t.day.numberPaused(
            alert.title,
            t.chatPauses[alert.reason] ?? alert.reason,
            formatMoment(alert.paused_at),
          )}{" "}
          <SectionLink section="chat" view="numbers" name={t.chat.numbers} />
        </p>
      ))}
      {/* Менеджер ведёт клиента, а его сообщений не видит: добавляет на номер РОП (T77). */}
      {alerts.blind?.map((row) => (
        <p key={`${row.owner} ${row.title}`} className="alert-line num" role="status">
          {t.day.chatBlind(row.owner, row.title, row.clients)}{" "}
          <SectionLink section="chat" view="numbers" name={t.chat.numbers} />
        </p>
      ))}
      {role?.troubles?.map((trouble) => {
        const place = troublePlace(trouble.kind);
        return (
          <p key={trouble.kind} className="alert-line num" role="status">
            {troubleText(trouble)}{" "}
            {place && <SectionLink section={place[0]} view={place[1]} name={place[2]} />}
          </p>
        );
      })}
      {/* У кого стоит плитка «Обмен с 1С», тот видит это в ней. */}
      {role && !role.exchange && <OnecLate what="day" />}
      {reading && !failed && <p className="muted loading">{t.loading}</p>}
      {/* Сделка ушла с «Нового лида» — и пропадала из «Лидов и сделок»: все открытые сделки стоят в
          воронке, число ведёт туда (T62, круг 73). */}
      {(all || view === "deals") && sales && day && (
        <p className="muted num">
          {t.day.summary(day.open, day.later)}{" "}
          <SectionLink section="clients" view="board" name={t.clients.views.board} />
        </p>
      )}
      {all && role && !phone && <DayTiles day={role} menu={me.menu} />}
      {all && role && phone && <DayTiles day={role} menu={me.menu} part="waits" />}
      {ahead && waitsMe && <div className="day-grid">{waitsMe}</div>}
      {all && role && phone && money && <DayTiles day={role} menu={me.menu} part="numbers" />}
      <div className="day-grid">
        {shown("deals") && sales && day && (day.totals.free > 0 || blind) && (
          <FreeLeads
            {...{ day, size, blind, error }}
            onMore={more}
            onRetry={reload}
            onOpen={setOpen}
            onChanged={reload}
            onBlind={setBlind}
          />
        )}
        {all && role && <DayBlocks day={role} onChanged={reload} />}
        {all && (role?.arrived ?? 0) > 0 && (
          <ArrivedBlock turn={turn} canWrite={canWrite(me)} onOpen={setOrder} onChanged={reload} />
        )}
        {all && role?.answers && role.answers.length > 0 && (
          <section className="day-block">
            <h2>
              {t.claims.answers}
              <span className="num">{formatCount(role.answers.length)}</span>
            </h2>
            <ul className="task-list">
              {role.answers.map((row) => (
                <li key={row.id}>
                  <button className="task-open" type="button" onClick={() => setClaim(row.id)}>
                    <b>{nameText(row.client.name)}</b>
                    <small className="num">
                      {[t.claims.decisions[row.decision], row.product?.name]
                        .filter(Boolean)
                        .join(DOT)}
                    </small>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {all && role?.acts && role.acts.length > 0 && (
          <section className="day-block">
            <h2>
              {t.roleDay.acts}
              <span className="num">{formatCount(role.acts.length)}</span>
            </h2>
            <ul className="task-list">
              {role.acts.map((act) => (
                <li key={act.id}>
                  <button className="task-open" type="button" onClick={() => setActsOf(act)}>
                    <b>{nameText(act.client)}</b>
                    <small className={act.status === "failed" ? "late num" : "num"}>
                      {actStatus(act)}
                    </small>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {all && role?.papers && role.papers.length > 0 && (
          <section className="day-block">
            <h2>
              {t.roleDay.papers}
              <span className="num">{formatCount(role.papers.length)}</span>
            </h2>
            <ul className="task-list">
              {role.papers.map((row) => (
                <li key={row.order_id}>
                  <button
                    className="task-open"
                    type="button"
                    onClick={() => setOrder(row.order_id)}
                  >
                    <b>{nameText(row.client)}</b>
                    <small className="num">
                      {t.orders.title(row.order_id)}
                      {DOT}
                      {t.roleDay.papersLine(row.ready, row.refused)}
                    </small>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {all && (role?.asks ?? 0) > 0 && <AskBlock turn={turn} onChanged={reload} />}
        {all && (role?.payments ?? 0) > 0 && (
          <section className="day-block">
            <h2>
              {t.day.payments}
              <span className="num">{formatCount(role?.payments ?? 0)}</span>
            </h2>
            <p className="day-line num">
              {t.day.paymentsLine(role?.payments ?? 0)}
              <button
                className="ghost compact"
                type="button"
                onClick={() => openSection("payments")}
              >
                {t.day.openPayments}
              </button>
            </p>
          </section>
        )}
        {all && role?.purchases != null && (role.purchases > 0 || buys) && (
          <PurchaseBlock turn={turn} onChanged={reload} onOpen={setOrder} showEmpty={buys} />
        )}
        {all && role?.supply != null && (role.supply > 0 || buys) && (
          <SupplyBlock turn={turn} onChanged={reload} />
        )}
        {all && role?.to_buy && <BuyBlock buy={role.to_buy} />}
        {!ahead && waitsMe}
        {sales && day && (
          <>
            {shown("deals") && deals("terms", t.day.terms, t.day.termsHint, true)}
            {shown("tasks") && tasks(t.day.overdue, "overdue")}
            {shown("tasks") && tasks(t.day.today, "today")}
            {shown("clients") && clients(t.rhythm.atRisk, "risk")}
            {shown("clients") && clients(t.rhythm.dueToday, "due")}
            {shown("deals") && deals("leads", t.day.leads)}
            {shown("deals") && deals("idle", t.day.idle, t.day.idleHint)}
          </>
        )}
      </div>
      {all && quiet.length > 0 && <p className="muted">{t.day.quiet(quiet)}</p>}
      {!reading && !failed && role && nothingToday(role, orders.length) && (
        <Empty title={t.day.nothing} hint={t.day.nothingHint} />
      )}
      {all && role && phone && !money && <DayTiles day={role} menu={me.menu} part="numbers" />}
      {/* В карточке клиента акты стоят далеко внизу: здесь они сразу перед глазами. */}
      {actsOf && (
        <Modal title={nameText(actsOf.client)} onClose={() => setActsOf(null)}>
          {/* Клиент ждёт акт: файл скачали — следующий шаг написать ему. */}
          <p className="card-line">
            {openClient && (
              <button
                className="link with-icon"
                type="button"
                onClick={() => openClient(actsOf.client_id)}
              >
                <UserRound aria-hidden="true" />
                {t.clients.openCard}
              </button>
            )}
            {canWrite(me) && <WriteButton clientId={actsOf.client_id} />}
          </p>
          <ActPart clientId={actsOf.client_id} />
        </Modal>
      )}
      {claim !== null && (
        <ClaimWindow
          me={me}
          claimId={claim}
          onClose={() => {
            setClaim(null);
            reload();
          }}
        />
      )}
      {open !== null && (
        <DealWindow
          me={me}
          dealId={open}
          onClose={(changed) => {
            setOpen(null);
            if (changed) reload();
          }}
        />
      )}
      {order !== null && (
        <OrderWindow
          key={order}
          me={me}
          orderId={order}
          onOpen={setOrder}
          onClose={() => {
            setOrder(null);
            reload();
          }}
        />
      )}
      {adding && (
        <LeadForm
          me={me}
          onClose={(deal) => {
            setAdding(false);
            if (deal) {
              reload();
              setOpen(deal.id);
            }
          }}
        />
      )}
    </>
  );
}
