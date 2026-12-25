import { useContext, useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { UserRound } from "lucide-react";
import { askFirst } from "../ask";
import { getJson, postJson } from "../api";
import type { Me } from "../api";
import {
  agreedText,
  eventText,
  needsOutcome,
  needsSample,
  stageName,
  taskText,
  useDealsMeta,
} from "../deals";
import { nameText } from "../dialogName";
import {
  DOT,
  formatMoment,
  fromLocalInput,
  nextDue,
  quoted,
  shiftDay,
  toLocalInput,
  today,
} from "../format";
import {
  afterMove,
  freshText,
  cardFault,
  problemText,
  useAgain,
  useCardClosed,
  usePickedInView,
} from "../hooks";
import { OpenClient } from "../nav";
import { canWrite } from "../rights";
import { t } from "../strings";
import { windowSaved } from "../typed";
import type { DealFull, RhythmSignal, TaskItem } from "../types";
import { FaultLine, KeptOption, Modal, Reading, SectionLink, TextField } from "../ui";
import type { Fault } from "../ui";
import OrderWindow from "./OrderWindow";
import { ClaimWindow } from "./Claims";
import { useWaitQuestion } from "./waitQuestion";
import { DealOrders, DealTerms } from "./OrdersPart";
import { DealSamples } from "./Samples";
import { ClientWaits } from "./Waits";
import WriteButton from "./WriteButton";

const DEALS = "/api/v1/deals";

// Окно сделки: этап, квалификация, задачи, отказ или успех, история.
export default function DealWindow(props: {
  me: Me;
  dealId: number;
  onClose: (changed: boolean) => void;
}) {
  const { me } = props;
  const openClient = useContext(OpenClient);
  const meta = useDealsMeta();
  const [deal, setDeal] = useState<DealFull | null>(null);
  const [facts, setFacts] = useState<Record<string, string>>({});
  const [changed, setChanged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [fault, setFault] = useState<Fault>(null);
  const [again, retry] = useAgain(setError);
  const [title, setTitle] = useState("");
  const [due, setDue] = useState(() => toLocalInput(nextDue(new Date())));
  const [losing, setLosing] = useState(false);
  const [orderOpen, setOrderOpen] = useState<number | null>(null);
  const [claimOpen, setClaimOpen] = useState<number | null>(null);
  // Растёт, когда закрыли окно поверх сделки: заказы и образцы сделки читаются заново.
  const [turn, setTurn] = useState(0);
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const asks = useWaitQuestion(reason, deal?.client_waits ?? [], t.demand.waitsNow);
  // Этапы воронки приходят отдельным ответом: ряд ставим к этапу, когда пришли оба.
  const strip = usePickedInView<HTMLOListElement>(meta && deal?.stage);

  // Квалификацию пишет своя кнопка. Другой шаг сделки и новое чтение её правку не стирают
  // (D-210): before — сделка, с которой человек начал правку.
  const shown = useRef<DealFull | undefined>(undefined);
  const factsPart = useRef<HTMLElement>(null);
  const samplesPart = useRef<HTMLDivElement>(null);
  function show(next: DealFull, written = false) {
    const before = written ? undefined : shown.current;
    shown.current = next;
    setDeal(next);
    setFacts((typed) => {
      const kept = Object.entries(typed).filter(
        ([name, value]) => before && value !== (before.facts[name] ?? ""),
      );
      return { ...next.facts, ...Object.fromEntries(kept) };
    });
  }

  useEffect(() => {
    let active = true;
    getJson<DealFull>(`${DEALS}/${props.dealId}`)
      .then((data) => {
        if (active) show(data);
      })
      .catch((problem) => {
        if (active) setError(cardFault(problem, t.deals.notYours));
      });
    return () => {
      active = false;
    };
  }, [props.dealId, again]);
  // Поверх сделки закрыли заказ, образцы или карточку клиента: этап, город и списки могли
  // смениться. Прошлый отказ уходит: его причину человек мог только что исправить.
  function reread() {
    setTurn((value) => value + 1);
    setFault(null);
    retry();
  }
  useCardClosed(reread);

  // Шаг уже сделан под открытым окном: сделка показывает себя заново, слова стоят у этапов.
  async function refused(at: string, problem: unknown) {
    const fresh = await afterMove(problem, () => getJson<DealFull>(`${DEALS}/${props.dealId}`));
    if (fresh) {
      show(fresh);
      setChanged(true);
    }
    setFault(
      fresh ? { at: "/stage", text: freshText(problem) } : { at, text: problemText(problem) },
    );
  }

  async function send(path: string, body: object = {}) {
    setBusy(true);
    setFault(null);
    try {
      const next = await postJson<DealFull>(`${DEALS}/${props.dealId}${path}`, body);
      show(next, path === "/facts");
      setChanged(true);
      if (path === "/facts") windowSaved(factsPart.current);
      return true;
    } catch (problem) {
      await refused(path, problem);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function mark(taskId: number, step: "done" | "reopen") {
    setBusy(true);
    setFault(null);
    try {
      await postJson(`${DEALS}/tasks/${taskId}/${step}`);
      show(await getJson<DealFull>(`${DEALS}/${props.dealId}`));
      setChanged(true);
    } catch (problem) {
      await refused("/done", problem);
    } finally {
      setBusy(false);
    }
  }

  async function addTask(event: FormEvent) {
    event.preventDefault();
    if (await send("/tasks", { title, due_at: fromLocalInput(due) })) setTitle("");
  }

  const close = () => props.onClose(changed);
  if (!deal) {
    return (
      <Modal title={t.deals.window} card={{ kind: "deal", id: props.dealId }} wide onClose={close}>
        <Reading error={error} onRetry={retry} />
      </Modal>
    );
  }
  const wanted = deal.lost_reason === "no_product" && me.actions.includes("orders.work");
  const stages = meta?.funnels.find((item) => item.code === deal.funnel)?.stages ?? [];
  const index = stages.findIndex((item) => item.code === deal.stage);
  const open = deal.result === "open";
  const last = index === stages.length - 1;
  // Этап впереди, на который можно перейти. Остальные кнопки выглядели живыми и отвечали отказом
  // «Этот переход между этапами запрещён», а какой разрешён — не говорили (T62, круг 73).
  const ahead = stages.slice(index + 1).filter((item) => deal.next_stages.includes(item.code));
  const nextHint = ahead.length
    ? t.deals.stageHint(
        ahead.map((item) => quoted(stageName(deal.funnel, item.code))).join(t.deals.or),
      )
    : "";
  // Дальше сделку ведут условия клиента: РОП задаёт их здесь, менеджер ждёт РОП.
  const waited = quoted(stageName(deal.funnel, deal.needs_terms));
  const approves = me.actions.includes("orders.terms");
  const awaits = approves ? t.deals.stageTerms(waited) : t.deals.stageAwaits(waited);
  const dirty = (meta?.facts ?? []).some(
    (name) => (facts[name] ?? "") !== (deal.facts[name] ?? ""),
  );
  const canAssign = me.actions.includes("deals.all");
  // Чего не хватает для следующего этапа. Поле, которое человек уже набрал, не просим.
  const empty = deal.missing.filter((name) => name !== "city" && !facts[name]?.trim());
  const needs = t.deals.stageNeeds(
    empty.map((name) => t.dealFacts[name] ?? name),
    deal.missing.includes("city"),
  );

  // Шаг берёт то, что на экране: набранная квалификация сначала пишется, потом меняется этап.
  // CRM отвечала «заполните квалификацию» человеку, который её заполнил (T62, круг 73).
  async function step(code: string, forward: boolean) {
    if (forward && dirty && deal?.missing.length && !(await send("/facts", facts))) return;
    await send("/stage", { stage: code });
  }

  // Сделка на 6-м этапе несёт 5 прошлых задач: они стояли выше заказов и формы новой задачи.
  // «Вернуть» человек ищет сразу после «Готово», поэтому такая задача остаётся на виду.
  const live = deal.tasks.filter((task) => task.state === "open" || task.can_reopen);
  const past = deal.tasks.filter((task) => !live.includes(task));
  const taskRow = (task: TaskItem) => (
    <li key={task.id} className={task.state === "open" ? "" : "closed"}>
      <span>
        <b>{taskText(task)}</b>
        <small className={task.overdue ? "late num" : "num"}>
          {[
            formatMoment(task.due_at),
            task.assignee,
            task.state === "done"
              ? t.deals.taskDone
              : task.state === "cancelled"
                ? t.deals.taskCancelled
                : "",
          ]
            .filter(Boolean)
            .join(DOT)}
        </small>
      </span>
      {/* Сигнал закрывает результат: форма «Сигналы» стоит выше (D-262). */}
      {/* Задачу об образцах закрывает заявка ниже: «Готово» оставляло её без отзыва (D-309). */}
      {task.state === "open" && needsSample(task) && (
        <button
          className="ghost"
          type="button"
          onClick={() => samplesPart.current?.scrollIntoView({ block: "start" })}
        >
          {t.samples.taskOpen}
        </button>
      )}
      {task.state === "open" && !needsOutcome(task) && !needsSample(task) && (
        <button
          className="ghost"
          type="button"
          disabled={busy}
          onClick={() => void mark(task.id, "done")}
        >
          {t.deals.done}
        </button>
      )}
      {task.can_reopen && (
        <button
          className="link"
          type="button"
          disabled={busy}
          onClick={() => void mark(task.id, "reopen")}
        >
          {t.undo.back}
        </button>
      )}
    </li>
  );

  return (
    <Modal
      title={nameText(deal.client)}
      card={{ kind: "deal", id: props.dealId }}
      wide
      onClose={close}
    >
      <p className="card-line">
        <span className="badge">{t.dealFunnels[deal.funnel] ?? deal.funnel}</span>
        {deal.source && <span className="badge">{t.dealSources[deal.source] ?? deal.source}</span>}
        <span>{[deal.city, deal.title].filter(Boolean).join(DOT)}</span>
        {openClient && (
          <button
            className="link with-icon"
            type="button"
            onClick={() => openClient(deal.client_id)}
          >
            <UserRound aria-hidden="true" />
            {t.clients.openCard}
          </button>
        )}
        {canWrite(me) && <WriteButton clientId={deal.client_id} />}
      </p>
      {!open && (
        <p className={deal.result === "won" ? "ok-line" : "error-line"} role="status">
          {deal.result === "won"
            ? t.deals.resultWon
            : t.deals.resultLost(
                [t.dealReasons[deal.lost_reason] ?? deal.lost_reason, deal.lost_note]
                  .filter(Boolean)
                  .join(". "),
              )}
        </p>
      )}
      {!open && deal.can_return && (
        <div className="deal-ends">
          <button
            className="ghost"
            type="button"
            disabled={busy}
            onClick={() => void send("/reopen")}
          >
            {t.deals.reopen}
          </button>
        </div>
      )}
      <FaultLine fault={fault} at="/reopen" />
      {/* Товара не было — клиента позовут, когда он придёт (D-312). */}
      {wanted && (
        <ClientWaits
          clientId={deal.client_id}
          client={nameText(deal.client)}
          turn={turn}
          onOpen={setOrderOpen}
        />
      )}
      {deal.before && (
        <p className="form-hint">
          {t.deals.before(
            formatMoment(deal.before.at),
            [t.dealReasons[deal.before.reason] ?? deal.before.reason, deal.before.note]
              .filter(Boolean)
              .join(". "),
            deal.before.owner,
          )}
        </p>
      )}
      {deal.funnel === "return" && (
        <ReturnPart
          deal={deal}
          busy={busy}
          reasons={meta?.reasons ?? []}
          refused={<FaultLine fault={fault} at="/outcome" />}
          onSend={send}
        />
      )}
      {deal.funnel === "complaint" && (
        <p className="form-hint">
          {t.claims.inDeal}{" "}
          {deal.claim_id !== null && me.menu.includes("claims") && (
            <button className="link num" type="button" onClick={() => setClaimOpen(deal.claim_id)}>
              {t.claims.title(deal.claim_id)}
            </button>
          )}
        </p>
      )}
      <section className="card-part">
        <h3>{t.deals.stage}</h3>
        <ol className="stage-steps" ref={strip}>
          {stages.map((item, at) => (
            <li key={item.code}>
              <button
                type="button"
                className={
                  at === index ? "stage-step now" : at < index ? "stage-step past" : "stage-step"
                }
                aria-current={at === index ? "step" : undefined}
                disabled={busy || !deal.next_stages.includes(item.code)}
                onClick={() => void step(item.code, at > index)}
              >
                {stageName(deal.funnel, item.code)}
              </button>
            </li>
          ))}
        </ol>
        <FaultLine fault={fault} at="/stage" />
        {open && (
          <p className="muted">
            {[
              deal.due_at
                ? deal.overdue
                  ? t.deals.overdueLine
                  : (deal.waits ? t.deals.waitsLine : t.deals.dueLine)(formatMoment(deal.due_at))
                : "",
              deal.placed ? t.deals.placed : deal.needs_terms ? awaits : deal.waits ? "" : nextHint,
            ]
              .filter(Boolean)
              .join(". ")}
          </p>
        )}
        {needs && <p className="form-hint">{needs}</p>}
        {deal.needs_terms && approves && (
          <DealTerms
            clientId={deal.client_id}
            turn={turn}
            onDone={() => {
              setChanged(true);
              reread();
            }}
          />
        )}
        {open && deal.funnel !== "complaint" && (
          <>
            <FaultLine fault={fault} at="/won" />
            <div className="deal-ends">
              {last && (
                <button
                  className={deal.funnel === "return" ? "ghost" : "primary compact"}
                  type="button"
                  disabled={busy}
                  onClick={async () => {
                    if (await askFirst(t.deals.wonAsk)) void send("/won");
                  }}
                >
                  {deal.funnel === "new_client" ? t.deals.won : t.deals.wonOther}
                </button>
              )}
              {/* В «Возврате клиента» отказ — это результат «Клиент ушёл», он уже есть выше. */}
              {!losing && deal.funnel !== "return" && (
                <button
                  className="ghost"
                  type="button"
                  disabled={busy}
                  onClick={() => setLosing(true)}
                >
                  {t.deals.lost}
                </button>
              )}
            </div>
            {losing && (
              <div className="form card-form">
                <div className="pair">
                  <label className="field">
                    {t.deals.lostReason}
                    <select value={reason} onChange={(event) => setReason(event.target.value)}>
                      <option value="">{t.deals.pickReason}</option>
                      {(meta?.reasons ?? []).map((code) => (
                        <option key={code} value={code}>
                          {t.dealReasons[code] ?? code}
                        </option>
                      ))}
                    </select>
                  </label>
                  <TextField label={t.deals.lostNote} value={note} onChange={setNote} />
                </div>
                {asks.block}
                <FaultLine fault={fault} at="/lost" />
                <div className="actions">
                  <button
                    className="ghost"
                    type="button"
                    disabled={busy}
                    onClick={() => setLosing(false)}
                  >
                    {t.deals.keep}
                  </button>
                  <button
                    className="ghost danger"
                    type="button"
                    disabled={busy || reason === ""}
                    onClick={() => void send("/lost", { reason, note, ...asks.body })}
                  >
                    {t.deals.confirmLost}
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </section>

      <section className="card-part">
        <h3>{t.deals.tasks}</h3>
        <ul className="task-list">{live.map(taskRow)}</ul>
        {past.length > 0 && (
          <details className="past-tasks">
            <summary>{t.deals.pastTasks(past.length)}</summary>
            <ul className="task-list">{past.map(taskRow)}</ul>
          </details>
        )}
        <FaultLine fault={fault} at="/done" />
        {open && (
          <form className="task-add" onSubmit={addTask}>
            <TextField label={t.deals.taskTitle} required value={title} onChange={setTitle} />
            <label className="field">
              {t.deals.taskDue}
              <input
                type="datetime-local"
                required
                min={`${today()}T00:00`}
                max={`${shiftDay(today(), 729)}T23:59`}
                value={due}
                onChange={(event) => setDue(event.target.value)}
              />
            </label>
            <button className="ghost" type="submit" disabled={busy}>
              {t.deals.addTask}
            </button>
          </form>
        )}
        <FaultLine fault={fault} at="/tasks" />
      </section>

      {me.menu.includes("orders") && deal.funnel !== "complaint" && (
        <DealOrders clientId={deal.client_id} turn={turn} open={open} onOpen={setOrderOpen} />
      )}

      <section className="card-part">
        <h3>{t.deals.owner}</h3>
        {canAssign && open ? (
          <label className="field">
            <select
              aria-label={t.deals.owner}
              value={deal.owner_id ?? ""}
              disabled={busy}
              onChange={(event) => void send("/owner", { owner_id: Number(event.target.value) })}
            >
              {deal.owner_id === null && <option value="">{t.deals.noOwner}</option>}
              <KeptOption value={deal.owner_id} among={meta?.people ?? []} name={deal.owner} />
              {(meta?.people ?? []).map((person) => (
                <option key={person.id} value={person.id}>
                  {person.name}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <p>{deal.owner || t.deals.noOwner}</p>
        )}
        {deal.closed_chat !== null && (
          <p className="alert-line" role="status">
            {canAssign ? (
              <>
                {t.deals.closedChat(deal.owner, deal.closed_chat)}{" "}
                <SectionLink section="chat" view="numbers" name={t.chat.numbers} />
              </>
            ) : (
              t.deals.closedChatMine
            )}
          </p>
        )}
        <FaultLine fault={fault} at="/owner" />
      </section>

      {deal.funnel === "new_client" && (
        <section className="card-part" ref={factsPart}>
          <h3>{t.deals.facts}</h3>
          <div className="form card-form">
            <div className="pair">
              {(meta?.facts ?? []).map((name) => (
                <TextField
                  key={name}
                  label={t.dealFacts[name] ?? name}
                  value={facts[name] ?? ""}
                  onChange={(value) => setFacts((old) => ({ ...old, [name]: value }))}
                />
              ))}
            </div>
            <FaultLine fault={fault} at="/facts" />
            {open && dirty && (
              <div className="actions">
                <button
                  className="ghost"
                  type="button"
                  disabled={busy}
                  onClick={() => void send("/facts", facts)}
                >
                  {t.deals.saveFacts}
                </button>
              </div>
            )}
          </div>
        </section>
      )}

      {(deal.funnel === "new_client" || deal.funnel === "growth") &&
        me.menu.includes("samples") && (
          <div ref={samplesPart}>
            <DealSamples me={me} dealId={deal.id} turn={turn} open={open} onChanged={reread} />
          </div>
        )}

      {deal.events.length > 0 && (
        <section className="card-part">
          <h3>{t.deals.history}</h3>
          <ul className="events">
            {deal.events.map((event, at) => (
              <li key={at}>
                <span>{eventText(deal.funnel, event)}</span>
                <small className="num">
                  {[formatMoment(event.at), event.by].filter(Boolean).join(DOT)}
                </small>
              </li>
            ))}
          </ul>
        </section>
      )}
      {claimOpen !== null && (
        <ClaimWindow
          me={me}
          claimId={claimOpen}
          onClose={(moved) => {
            setClaimOpen(null);
            if (moved) setChanged(true);
            reread();
          }}
        />
      )}
      {orderOpen !== null && (
        <OrderWindow
          key={orderOpen}
          me={me}
          orderId={orderOpen}
          onOpen={setOrderOpen}
          onClose={() => {
            setOrderOpen(null);
            // Оплаченный и отгруженный заказ закрывает сделку (D-253).
            reread();
          }}
        />
      )}
    </Modal>
  );
}

// Сигнал «Возврат клиента»: почему система создала сделку и 3 результата сигнала.
function ReturnPart(props: {
  deal: DealFull;
  busy: boolean;
  reasons: string[];
  refused: ReactNode;
  onSend: (path: string, body: object) => Promise<boolean>;
}) {
  const { deal } = props;
  const facts = deal.facts as unknown as {
    signals?: RhythmSignal[];
    outcome?: string;
    on?: string | null;
  };
  // Завтра: самая ранняя дата результата.
  const [tomorrow] = useState(() => shiftDay(today(), 1));
  const [outcome, setOutcome] = useState("will_order");
  const [day, setDay] = useState(tomorrow);
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const asks = useWaitQuestion(reason, deal.client_waits ?? [], t.demand.waitsNow);
  const open = deal.result === "open";
  const r = t.rhythm;
  const hint =
    outcome === "will_order"
      ? r.willOrderHint
      : outcome === "postpone"
        ? r.postponeHint
        : r.leftHint;
  return (
    <section className="card-part">
      <h3>{r.signals}</h3>
      <ul className="signal-list">
        {(facts.signals ?? []).map((item) => (
          <li key={item.code}>
            {item.status && (
              <span className="badge status-refused">{t.rhythmStatus[item.status]}</span>
            )}
            {t.rhythmSignals[item.code]?.(item) ?? item.code}
          </li>
        ))}
      </ul>
      {open && (
        <div className="form outcome-form">
          {/* Записанный результат окно не показывало и снова просило «закрыть сигнал». */}
          {facts.outcome && (
            <p className="outcome-now num">
              <b>{agreedText({ outcome: facts.outcome, on: facts.on ?? null })}</b>
            </p>
          )}
          <p className="muted">{facts.outcome ? r.again : r.outcomeHint}</p>
          <span className="switch" role="group">
            {Object.entries(t.dealOutcomes).map(([code, label]) => (
              <button
                key={code}
                type="button"
                aria-pressed={outcome === code}
                onClick={() => setOutcome(code)}
              >
                {label}
              </button>
            ))}
          </span>
          <p className="muted">{hint}</p>
          {outcome === "left" ? (
            <div className="pair">
              <label className="field">
                {t.deals.lostReason}
                <select value={reason} onChange={(event) => setReason(event.target.value)}>
                  <option value="">{t.deals.pickReason}</option>
                  {props.reasons.map((code) => (
                    <option key={code} value={code}>
                      {t.dealReasons[code] ?? code}
                    </option>
                  ))}
                </select>
              </label>
              <TextField label={t.deals.lostNote} value={note} onChange={setNote} />
            </div>
          ) : (
            <label className="field">
              {r.outcomeDate}
              <input
                type="date"
                min={tomorrow}
                max={shiftDay(tomorrow, 179)}
                value={day}
                onChange={(e) => setDay(e.target.value)}
              />
            </label>
          )}
          {outcome === "left" && asks.block}
          {props.refused}
          <div className="actions">
            <button
              className="primary compact"
              type="button"
              disabled={props.busy || (outcome === "left" && !reason)}
              onClick={() =>
                void props.onSend("/outcome", {
                  outcome,
                  on: outcome === "left" ? null : day,
                  reason,
                  note,
                  ...(outcome === "left" && asks.body),
                })
              }
            >
              {r.save}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
