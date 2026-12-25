import { useContext, useState } from "react";
import { planView, tilePlace, tilesThatWait } from "../dayViews";
import { stageName } from "../deals";
import { postJson } from "../api";
import { formatCount, formatDate, formatMoment, monthName, today } from "../format";
import { refusal } from "../hooks";
import { OpenDialog, OpenSection } from "../nav";
import { formatMetric } from "../reports";
import { t } from "../strings";
import type { Leave, Moved, RoleDay } from "../types";
import { nameText } from "../dialogName";
import { FaultLine, NoteLine, SectionLink, Tiles } from "../ui";
import type { Fault } from "../ui";
import { NOBODY, TransferWindow } from "./TransferWindow";

const r = t.roleDay;

type TileProps = {
  label: string;
  value: number | string;
  note: string;
  late?: boolean;
  place: [section: string, view: string] | null;
};

// Плитка числа. Нажатие открывает представление, где лежит это число (dayViews.tilePlace).
function Tile({ label, value, note, late = false, place }: TileProps) {
  const open = useContext(OpenSection);
  const body = (
    <>
      <span>{label}</span>
      <b className="num">{typeof value === "number" ? formatCount(value) : value}</b>
      <small className={late ? "late num" : "num"}>{note}</small>
    </>
  );
  if (!place) return <div className="stat-tile day-tile">{body}</div>;
  return (
    <button className="stat-tile day-tile" type="button" onClick={() => open(...place)}>
      {body}
    </button>
  );
}

// Деньги компании (S47): числа панелей «Продажи» и «Долги». Плитка открывает «Отчёты».
function moneyTiles(day: RoleDay, menu: string[]) {
  return (day.money ?? []).map((tile) => (
    <Tile
      key={tile.key}
      label={r.moneyLabels[tile.key] ?? t.reportMetrics[tile.key] ?? tile.key}
      value={formatMetric(tile.kind, tile.value)}
      note={r.moneyNotes[tile.key] ?? ""}
      late={tile.key === "overdue" && Number(tile.value) > 0}
      place={tilePlace(tile.key, menu)}
    />
  ));
}

// Плитки роли: деньги, обмен с 1С, согласования, риски, агент (вкладка «Роли и экраны»).
// part — телефон показывает дела и числа отдельно: дела стоят первыми (T62, круг 104).
export function DayTiles(props: { day: RoleDay; menu: string[]; part?: "waits" | "numbers" }) {
  const { day, menu, part } = props;
  const tiles = moneyTiles(day, menu);
  if (day.exchange) {
    const { state, at, base } = day.exchange;
    const lastAt = base === "second" ? r.exchangeSecondAt : r.exchangeAt;
    tiles.push(
      <Tile
        key="exchange"
        label={r.exchange}
        value={t.exchangeStates[state] ?? state}
        note={at ? lastAt(formatMoment(at)) : r.exchangeNone}
        late={state !== "ok"}
        place={tilePlace("exchange", menu)}
      />,
    );
  }
  const campaigns = day.approvals?.campaigns;
  if (campaigns != null) {
    tiles.push(
      <Tile
        key="campaigns"
        label={r.campaigns}
        value={campaigns}
        note=""
        place={tilePlace("campaigns", menu)}
      />,
    );
  }
  const claims = day.approvals?.claims;
  if (claims) {
    tiles.push(
      <Tile
        key="claims"
        label={r.claims}
        value={claims.count}
        note={claims.late > 0 ? r.claimsLate(claims.late) : claims.count > 0 ? r.inTime : ""}
        late={claims.late > 0}
        place={tilePlace("claims", menu)}
      />,
    );
  }
  // Маркетолог сохранил черновик сайта: публикует его этот человек (T62, круг 75).
  const site = day.approvals?.site;
  if (site) {
    tiles.push(
      <Tile
        key="site"
        label={r.site}
        value={site}
        note={r.siteNote}
        place={tilePlace("site", menu)}
      />,
    );
  }
  // План месяца (T62, круг 77): директор видит, что план ждёт его, РОП — что плана ещё нет.
  const planPlace = (month: string): TileProps["place"] =>
    menu.includes("reports") ? ["reports", planView(month)] : null;
  const plan = day.approvals?.plan;
  if (plan)
    tiles.push(
      <Tile key="plan" label={r.plan} value={monthName(plan)} note="" place={planPlace(plan)} />,
    );
  // РОП сохранил черновик сетки бонусов: в работу его вводит этот человек (T62, круг 78).
  const grids = day.approvals?.grids;
  if (grids)
    tiles.push(
      <Tile
        key="grids"
        label={r.grids}
        value={grids}
        note={r.gridsNote}
        place={tilePlace("grids", menu)}
      />,
    );
  const missing = day.plan_missing;
  if (missing) {
    const late = missing <= today();
    tiles.push(
      <Tile
        key="plan_missing"
        label={r.planMissing}
        value={monthName(missing)}
        note={late ? r.planLate : r.planSoon}
        late={late}
        place={planPlace(missing)}
      />,
    );
  }
  if (day.risk != null) {
    tiles.push(
      <Tile
        key="risk"
        label={r.risk}
        value={day.risk}
        note={r.riskNote}
        late={day.risk > 0}
        place={tilePlace("risk", menu)}
      />,
    );
  }
  if (day.agent) {
    const place = tilePlace("sent", menu);
    const { sent, handoffs, drafts, paused, lessons, failed = 0, failed_reason } = day.agent;
    // Запуск «работает», а клиенты без ответа: нет ключа, кончился лимит (T62, круг 120).
    if (failed > 0)
      tiles.push(
        <Tile
          key="agent_failed"
          label={r.agentFailed}
          value={failed}
          note={r.agentFailedNotes[failed_reason ?? ""] ?? r.agentFailedNote}
          late
          place={tilePlace("agent_failed", menu)}
        />,
      );
    // Агент замолчал сам или урок ждёт владельца: раньше CRM об этом не говорила (T62, круг 77).
    if (paused > 0)
      tiles.push(
        <Tile
          key="agent_paused"
          label={r.agentPaused}
          value={paused}
          note={r.agentPausedNote}
          late
          place={tilePlace("agent_paused", menu)}
        />,
      );
    if (lessons > 0)
      tiles.push(
        <Tile
          key="agent_lessons"
          label={r.agentLessons}
          value={lessons}
          note={r.agentLessonsNote}
          place={tilePlace("agent_lessons", menu)}
        />,
      );
    tiles.push(
      <Tile key="sent" label={r.agentSent} value={sent} note={r.today} place={place} />,
      <Tile key="handoffs" label={r.agentHandoffs} value={handoffs} note={r.today} place={place} />,
      <Tile key="drafts" label={r.agentDrafts} value={drafts} note={r.today} place={place} />,
    );
  }
  const waits = tilesThatWait(day);
  const shown = part
    ? tiles.filter((tile) => waits.includes(String(tile.key)) === (part === "waits"))
    : tiles;
  if (shown.length === 0) return null;
  return <Tiles kind="day-tiles">{shown}</Tiles>;
}

// Диалоги, где клиент ждёт ответа, и черновики агента: блок менеджера.
function Dialogs({
  dialogs,
  drafts,
  stuck,
}: {
  dialogs: NonNullable<RoleDay["dialogs"]>;
  drafts: number;
  stuck: number;
}) {
  const openDialog = useContext(OpenDialog);
  const openSection = useContext(OpenSection);
  const rest = dialogs.count - dialogs.items.length;
  return (
    <section className="day-block">
      <h2>
        {r.dialogs}
        <span className="num">{formatCount(dialogs.count)}</span>
      </h2>
      {stuck > 0 && (
        <p className="day-line num">
          <span className="late-line">{r.stuck(stuck)}</span>
          <button
            className="ghost compact"
            type="button"
            onClick={() => openSection("chat", "stuck")}
          >
            {r.openStuck}
          </button>
        </p>
      )}
      {dialogs.count === 0 && (
        <p className="muted">{dialogs.no_number ? r.noNumber : r.dialogsNone}</p>
      )}
      {dialogs.late > 0 && (
        <p className="late-line num">{r.dialogsLate(dialogs.late, dialogs.norm_minutes)}</p>
      )}
      <ul className="task-list">
        {dialogs.items.map((row) => (
          <li key={row.dialog_id}>
            <button
              className="task-open"
              type="button"
              onClick={() => openDialog?.(row.dialog_id, "", "waiting")}
            >
              <b>{nameText(row.name)}</b>
              <small className={row.late ? "late num" : "num"}>
                {r.waiting(formatMoment(row.since))}
              </small>
            </button>
          </li>
        ))}
      </ul>
      {rest > 0 && (
        <button className="link num" type="button" onClick={() => openSection("chat", "waiting")}>
          {r.more(rest)}
        </button>
      )}
      {drafts > 0 && (
        <p className="day-line num">
          {r.drafts(drafts)}
          <button
            className="ghost compact"
            type="button"
            onClick={() => openSection("chat", "waiting")}
          >
            {r.openChat}
          </button>
        </p>
      )}
    </section>
  );
}

// Нагрузка менеджеров: руководитель группы и РОП видят, кому передать работу.
function Load({ rows, onChanged }: { rows: NonNullable<RoleDay["load"]>; onChanged: () => void }) {
  const [from, setFrom] = useState<{ user_id: number; name: string } | null>(null);
  return (
    <section className="day-block">
      <h2>{r.load}</h2>
      {rows.length === 0 && <p className="muted">{r.loadNone}</p>}
      {rows.length > 0 && (
        <div className="report-table-wrap">
          <table className="report-table day-load">
            <thead>
              <tr>
                <th>{r.loadName}</th>
                <th className="num">{r.loadOpen}</th>
                <th className="num">{r.loadOverdue}</th>
                <th className="num">{r.loadToday}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.user_id}>
                  <td>
                    <div className="day-load-name">
                      <span>
                        {row.name || t.day.free}
                        {!row.active && <small className="late"> {r.loadOff}</small>}
                        {row.away && <small className="muted"> {r.loadAway}</small>}
                      </span>
                      {(row.rest ?? 0) > 0 && (
                        <small className="muted num">{r.loadRest(row.rest ?? 0)}</small>
                      )}
                      <button
                        className="link"
                        type="button"
                        onClick={() => setFrom({ ...row, name: row.name || t.day.free })}
                      >
                        {row.user_id === NOBODY ? r.spreadDo : r.transfer}
                      </button>
                    </div>
                  </td>
                  <td className="num">{row.open}</td>
                  <td className={row.overdue > 0 ? "num late" : "num"}>{row.overdue}</td>
                  <td className="num">{row.today}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {from !== null && (
        <TransferWindow
          from={from.user_id}
          name={from.name}
          onClose={(moved) => {
            setFrom(null);
            if (moved) onChanged();
          }}
        />
      )}
    </section>
  );
}

// Отпуска и замены (D-302). Руководитель возвращает работу 1 кнопкой, сотрудник видит, кто его
// замещает или кого замещает он.
function Leaves(props: { rows: Leave[]; boss: boolean; onChanged: () => void }) {
  const { rows, boss } = props;
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [fault, setFault] = useState<Fault>(null);

  async function back(row: Leave) {
    setBusy(true);
    setFault(null);
    try {
      const got = await postJson<Moved>(`/api/v1/deals/handovers/${row.id}/return`);
      setNote(r.leaveBackDone(row.source, got));
      props.onChanged();
    } catch (problem) {
      setFault(refusal(String(row.id), problem));
    } finally {
      setBusy(false);
    }
  }

  if (rows.length === 0 && !note) return null;
  return (
    <section className="day-block">
      <h2>{r.leaves}</h2>
      {!boss &&
        rows.map((row) => {
          const until = row.until && formatDate(row.until);
          return (
            <p className="num" key={row.id}>
              {row.role === "source"
                ? r.leaveSource(row.target, until)
                : r.leaveTarget(row.source, until)}
            </p>
          );
        })}
      {boss && rows.length > 0 && (
        <ul className="task-list leaves">
          {rows.map((row) => (
            <li key={row.id}>
              <span>
                <b>{row.source}</b>
                <small className="num">
                  {r.leaveRow(
                    row.target,
                    formatDate(row.since),
                    row.until && !row.over ? formatDate(row.until) : null,
                  )}
                </small>
                {row.over && row.until && (
                  <small className="late num">{r.leaveOver(formatDate(row.until))}</small>
                )}
              </span>
              <button
                className={row.over ? "primary compact" : "ghost compact"}
                type="button"
                aria-label={r.leaveBackOf(row.source)}
                disabled={busy}
                onClick={() => void back(row)}
              >
                {r.leaveBack}
              </button>
              <FaultLine fault={fault} at={String(row.id)} onFresh={props.onChanged} />
            </li>
          ))}
        </ul>
      )}
      <NoteLine note={note ? { ok: true, text: note } : null} />
    </section>
  );
}

// Упущенный спрос: товары, которых не было при сборке. Блок РОП для закупа.
function Missing(props: { rows: NonNullable<RoleDay["missing"]>; days: number; waiting: number }) {
  const { rows, days, waiting } = props;
  return (
    <section className="day-block">
      <h2>
        {r.missing(days)}
        <span className="num">{rows.length}</span>
      </h2>
      <p className="muted">{rows.length === 0 ? r.missingNone : r.missingHint}</p>
      {waiting > 0 && (
        <p className="day-line num">
          {r.waitingList(waiting)}{" "}
          <SectionLink section="orders" view="waiting" name={t.orders.tabs.waiting} />
        </p>
      )}
      <ul className="task-list">
        {rows.map((row) => (
          <li key={row.product_id}>
            <span>
              <b>{row.name}</b>
              <small className="num">{r.missingLine(row.clients, row.lines)}</small>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

// Воронка отдела (S49): открытые сделки по этапам и просрочка срока этапа.
function FunnelBlock({ funnel }: { funnel: NonNullable<RoleDay["funnel"]> }) {
  const open = useContext(OpenSection);
  const total = funnel.stages.reduce((sum, row) => sum + row.total, 0);
  return (
    <section className="day-block">
      <h2>
        {r.funnel(t.dealFunnels[funnel.funnel] ?? funnel.funnel)}
        <span className="num">{formatCount(total)}</span>
      </h2>
      <ul className="task-list">
        {funnel.stages.map((row) => (
          <li key={row.code}>
            <span>
              <b>{stageName(funnel.funnel, row.code)}</b>
              {row.late > 0 && <small className="late num">{r.stageLate(row.late)}</small>}
            </span>
            <b className="num">{formatCount(row.total)}</b>
          </li>
        ))}
      </ul>
      <p className="day-line num">
        {t.deals.closed30(funnel.won, funnel.lost)}
        <button className="ghost compact" type="button" onClick={() => open("clients", "board")}>
          {r.openFunnel}
        </button>
      </p>
    </section>
  );
}

// Блоки роли в сетке «Мой день». Блок есть, только если сервер его прислал.
export function DayBlocks({ day, onChanged }: { day: RoleDay; onChanged: () => void }) {
  return (
    <>
      <Leaves rows={day.handovers ?? []} boss={!!day.load} onChanged={onChanged} />
      {day.dialogs && (
        <Dialogs dialogs={day.dialogs} drafts={day.drafts ?? 0} stuck={day.stuck ?? 0} />
      )}
      {day.load && <Load rows={day.load} onChanged={onChanged} />}
      {day.funnel && <FunnelBlock funnel={day.funnel} />}
      {day.missing && (
        <Missing rows={day.missing} days={day.missing_days ?? 0} waiting={day.waiting ?? 0} />
      )}
    </>
  );
}
