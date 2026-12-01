import { useContext } from "react";
import { formatMoment } from "../format";
import { OpenDialog, OpenSection } from "../nav";
import { t } from "../strings";
import type { RoleDay } from "../types";

const r = t.roleDay;

type TileProps = { label: string; value: number; note: string; late?: boolean; section: string };

// Плитка числа. Нажатие открывает раздел, где сотрудник делает работу.
function Tile({ label, value, note, late = false, section }: TileProps) {
  const open = useContext(OpenSection);
  return (
    <button className="stat-tile day-tile" type="button" onClick={() => open(section)}>
      <span>{label}</span>
      <b className="num">{value}</b>
      <small className={late ? "late num" : "num"}>{note}</small>
    </button>
  );
}

// Плитки РОП: согласования и что агент сделал сегодня (вкладка «Роли и экраны»).
export function DayTiles({ day }: { day: RoleDay }) {
  const tiles = [];
  const campaigns = day.approvals?.campaigns;
  if (campaigns != null) {
    tiles.push(
      <Tile key="campaigns" label={r.campaigns} value={campaigns} note="" section="campaigns" />,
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
        section="claims"
      />,
    );
  }
  if (day.agent) {
    tiles.push(
      <Tile key="sent" label={r.agentSent} value={day.agent.sent} note={r.today} section="agent" />,
      <Tile
        key="handoffs"
        label={r.agentHandoffs}
        value={day.agent.handoffs}
        note={r.today}
        section="agent"
      />,
      <Tile
        key="drafts"
        label={r.agentDrafts}
        value={day.agent.drafts}
        note={r.today}
        section="agent"
      />,
    );
  }
  if (tiles.length === 0) return null;
  return <div className="stat-tiles day-tiles">{tiles}</div>;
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
            <button className="task-open" type="button" onClick={() => openDialog(row.dialog_id)}>
              <b>{row.name}</b>
              <small className={row.late ? "late num" : "num"}>
                {r.waiting(formatMoment(row.since))}
              </small>
            </button>
          </li>
        ))}
      </ul>
      {rest > 0 && <p className="muted num">{r.more(rest)}</p>}
      {drafts > 0 && (
        <p className="day-line num">
          {r.drafts(drafts)}
          <button className="ghost compact" type="button" onClick={() => openSection("chat")}>
            {r.openChat}
          </button>
        </p>
      )}
    </section>
  );
}

// Нагрузка менеджеров: руководитель группы и РОП видят, кому передать работу.
function Load({ rows }: { rows: NonNullable<RoleDay["load"]> }) {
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
                  <td>{row.name}</td>
                  <td className="num">{row.open}</td>
                  <td className={row.overdue > 0 ? "num late" : "num"}>{row.overdue}</td>
                  <td className="num">{row.today}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

// Упущенный спрос: товары, которых не было при сборке. Блок РОП для закупа.
function Missing({ rows, days }: { rows: NonNullable<RoleDay["missing"]>; days: number }) {
  return (
    <section className="day-block">
      <h2>
        {r.missing(days)}
        <span className="num">{rows.length}</span>
      </h2>
      <p className="muted">{rows.length === 0 ? r.missingNone : r.missingHint}</p>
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

// Блоки роли в сетке «Мой день». Блок есть, только если сервер его прислал.
export function DayBlocks({ day }: { day: RoleDay }) {
  return (
    <>
      {day.dialogs && <Dialogs dialogs={day.dialogs} drafts={day.drafts ?? 0} />}
      {day.load && <Load rows={day.load} />}
      {day.missing && <Missing rows={day.missing} days={day.missing_days ?? 0} />}
    </>
  );
}
