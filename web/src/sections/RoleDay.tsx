import { useContext, useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { tilePlace } from "../dayViews";
import { stageName, useDealsMeta } from "../deals";
import { formatMoment } from "../format";
import { problemText, useAgain } from "../hooks";
import { OpenDialog, OpenSection } from "../nav";
import { formatMetric } from "../reports";
import { t } from "../strings";
import type { RoleDay, WorkOf } from "../types";
import { nameText } from "../dialogName";
import { ErrorLine, Modal, Reading, Tiles } from "../ui";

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
      <b className="num">{value}</b>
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
export function DayTiles({ day, menu }: { day: RoleDay; menu: string[] }) {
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
        note={claims.late > 0 ? r.claimsLate(claims.late) : r.inTime}
        late={claims.late > 0}
        place={tilePlace("claims", menu)}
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
    const { sent, handoffs, drafts } = day.agent;
    tiles.push(
      <Tile key="sent" label={r.agentSent} value={sent} note={r.today} place={place} />,
      <Tile key="handoffs" label={r.agentHandoffs} value={handoffs} note={r.today} place={place} />,
      <Tile key="drafts" label={r.agentDrafts} value={drafts} note={r.today} place={place} />,
    );
  }
  if (tiles.length === 0) return null;
  return <Tiles kind="day-tiles">{tiles}</Tiles>;
}

// Диалоги, где клиент ждёт ответа, и черновики агента: блок менеджера.
function Dialogs({
  dialogs,
  drafts,
}: {
  dialogs: NonNullable<RoleDay["dialogs"]>;
  drafts: number;
}) {
  const openDialog = useContext(OpenDialog);
  const openSection = useContext(OpenSection);
  const rest = dialogs.count - dialogs.items.length;
  return (
    <section className="day-block">
      <h2>
        {r.dialogs}
        <span className="num">{dialogs.count}</span>
      </h2>
      {dialogs.count === 0 && <p className="muted">{r.dialogsNone}</p>}
      {dialogs.late > 0 && (
        <p className="late-line num">{r.dialogsLate(dialogs.late, dialogs.norm_minutes)}</p>
      )}
      <ul className="task-list">
        {dialogs.items.map((row) => (
          <li key={row.dialog_id}>
            <button
              className="task-open"
              type="button"
              onClick={() => openDialog(row.dialog_id, "", "waiting")}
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

// Передача работы сотрудника (S48): окно показывает, что уйдёт, и спрашивает кому.
function TransferWindow(props: { from: number; name: string; onClose: (moved: boolean) => void }) {
  const { from, onClose } = props;
  const meta = useDealsMeta();
  const [work, setWork] = useState<WorkOf | null>(null);
  const [to, setTo] = useState("");
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");

  useEffect(() => {
    let active = true;
    getJson<WorkOf>(`/api/v1/deals/work/${from}`)
      .then((data) => active && setWork(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [from, again]);

  async function send() {
    setBusy(true);
    setError("");
    try {
      const moved = await postJson<WorkOf>(`/api/v1/deals/work/${from}/transfer`, {
        to_id: Number(to),
      });
      setDone(r.transferDone(moved.deals, moved.tasks, moved.orders));
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const empty = work !== null && work.deals + work.tasks + work.rhythm + work.orders === 0;
  const people = (meta?.people ?? []).filter((person) => person.id !== from);
  return (
    <Modal title={r.transferTitle(props.name)} onClose={() => onClose(done !== "")}>
      {!work && <Reading error={error} onRetry={retry} />}
      {work && (
        <form
          className="form"
          onSubmit={(event) => {
            event.preventDefault();
            void send();
          }}
        >
          {!done && (
            <p className="num">
              {r.transferWhat(work.deals, work.tasks, work.rhythm, work.orders)}
            </p>
          )}
          {empty && <p className="muted">{r.transferNothing}</p>}
          {!empty && !done && (
            <>
              <p className="muted">{r.transferHint}</p>
              <label className="field">
                {r.transferTo}
                <select value={to} onChange={(event) => setTo(event.target.value)}>
                  <option value="">{r.transferPick}</option>
                  {people.map((person) => (
                    <option key={person.id} value={person.id}>
                      {person.name}
                    </option>
                  ))}
                </select>
              </label>
              {error && <ErrorLine text={error} />}
              <div className="actions">
                <button className="primary" type="submit" disabled={busy || to === ""}>
                  {r.transferDo}
                </button>
              </div>
            </>
          )}
          {done && (
            <p className="ok-line num" role="status">
              {done}
            </p>
          )}
        </form>
      )}
    </Modal>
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
                        {row.name}
                        {!row.active && <small className="late"> {r.loadOff}</small>}
                      </span>
                      <button className="link" type="button" onClick={() => setFrom(row)}>
                        {r.transfer}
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
      {waiting > 0 && <p className="day-line num">{r.waitingList(waiting)}</p>}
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
        <span className="num">{total}</span>
      </h2>
      <ul className="task-list">
        {funnel.stages.map((row) => (
          <li key={row.code}>
            <span>
              <b>{stageName(funnel.funnel, row.code)}</b>
              {row.late > 0 && <small className="late num">{r.stageLate(row.late)}</small>}
            </span>
            <b className="num">{row.total}</b>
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
      {day.dialogs && <Dialogs dialogs={day.dialogs} drafts={day.drafts ?? 0} />}
      {day.load && <Load rows={day.load} onChanged={onChanged} />}
      {day.funnel && <FunnelBlock funnel={day.funnel} />}
      {day.missing && (
        <Missing rows={day.missing} days={day.missing_days ?? 0} waiting={day.waiting ?? 0} />
      )}
    </>
  );
}
