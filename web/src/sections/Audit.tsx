import { useCallback, useContext, useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, Search } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import {
  actionCodes,
  AUDIT_GROUPS,
  auditViews,
  detailLabel,
  detailRows,
  detailText,
  emptyHint,
  objectTarget,
  objectText,
  targetText,
  personText,
} from "../audit";
import { DOT, formatStamp } from "../format";
import { problemText, useAgain, useDayTurn, useDebounced, useReveal } from "../hooks";
import { OpenClient, OpenDialog, OpenOrder, useViews, useStartView } from "../nav";
import { seenValue, useKept, useSeen } from "../place";
import { t } from "../strings";
import type { AuditPerson, AuditRow } from "../types";
import { Empty, Reading, SectionHead } from "../ui";
import { ofView } from "../viewPage";

const API = "/api/v1/audit";
const PAGE = 50;
const a = t.audit;

// Запись о заказе, клиенте или диалоге ведёт к нему. Раздела у сотрудника нет — ссылки нет.
function ObjectLink({ row, chat }: { row: AuditRow; chat: boolean }) {
  const openOrder = useContext(OpenOrder);
  const openClient = useContext(OpenClient);
  const openDialog = useContext(OpenDialog);
  const target = objectTarget(row);
  if (!target) return null;
  const [kind, id] = target;
  const open = { order: openOrder, client: openClient, dialog: chat ? openDialog : null }[kind];
  if (!open) return null;
  return (
    <button className="link" type="button" onClick={() => open(id)}>
      {a.open(targetText(row))}
    </button>
  );
}

function Row({ row, chat }: { row: AuditRow; chat: boolean }) {
  const [open, setOpen] = useState(false);
  const details = detailRows(row.data);
  const Icon = open ? ChevronDown : ChevronRight;
  const box = useReveal<HTMLLIElement>(open);
  return (
    <li className={open ? "audit-row open" : "audit-row"} ref={box}>
      <button type="button" className="row" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="num audit-time">{formatStamp(row.created_at)}</span>
        <span className="audit-actor">
          <b>{row.actor_name || a.system}</b>
        </span>
        <span className="audit-action">{t.auditActions[row.action] ?? row.action}</span>
        <span className="audit-object">{objectText(row)}</span>
        <Icon aria-hidden="true" />
      </button>
      {open && (
        <div className="audit-details">
          {details.length === 0 ? (
            <p className="muted">{a.noDetails}</p>
          ) : (
            <dl className="props">
              {details.map(([key, item]) => (
                <div key={key}>
                  <dt>{detailLabel(key, item, row.action)}</dt>
                  <dd>{detailText(row.action, key, item, row.names)}</dd>
                </div>
              ))}
            </dl>
          )}
          <ObjectLink row={row} chat={chat} />
          <p className="muted">
            {[
              row.actor_email && `${t.access.email}: ${row.actor_email}`,
              row.ip && `${a.ip}: ${row.ip}`,
              `${a.code}: ${row.action}`,
            ]
              .filter(Boolean)
              .join(DOT)}
          </p>
        </div>
      )}
    </li>
  );
}

// Раздел «Журнал действий»: группы — представления, фильтры: текст, сотрудник, период.
export default function Audit({ me }: { me: Me }) {
  const [group, setGroup] = useStartView("all");
  const [text, setText] = useKept("audit.text", "");
  const query = useDebounced(text.trim());
  const [actor, setActor] = useKept("audit.actor", "");
  const [dayFrom, setDayFrom] = useKept("audit.from", "");
  const [dayTo, setDayTo] = useKept("audit.to", "");
  const [people, setPeople] = useState<AuditPerson[]>([]);
  const [list, setList] = useState<{ view: string; rows: AuditRow[] } | null>(null);
  const rows = ofView(list, group)?.rows ?? null;
  // «Назад» раскрывает столько же строк, сколько человек видел (D-252).
  useSeen(`audit.rows|${group}`, rows?.length ?? 0);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  useDayTurn(retry);
  const turn = useRef(0);
  const filtered = Boolean(query || actor || dayFrom || dayTo);

  const views = auditViews(me.menu);
  useViews(
    views.map((key) => ({ key, label: a.views[key as keyof typeof a.views] })),
    group,
    setGroup,
  );

  useEffect(() => {
    let active = true;
    getJson<AuditPerson[]>(`${API}/people`)
      .then((list) => active && setPeople(list))
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  const load = useCallback(
    (before: number | null) =>
      getJson<AuditRow[]>(API, {
        groups: AUDIT_GROUPS[group],
        actor,
        q: query,
        actions: actionCodes(query, group),
        day_from: dayFrom,
        day_to: dayTo,
        limit: PAGE,
        ...(before === null ? {} : { before }),
      }),
    [group, actor, query, dayFrom, dayTo],
  );

  // Новые фильтры: список с начала. Ответ старого запроса не перекрывает новый.
  useEffect(() => {
    const mine = ++turn.current;
    const read = async () => {
      let page = await load(null);
      let all = page;
      while (page.length === PAGE && all.length < seenValue(`audit.rows|${group}`, 0)) {
        page = await load(all[all.length - 1].id);
        all = [...all, ...page];
      }
      return { all, full: page.length === PAGE };
    };
    read()
      .then(({ all, full }) => {
        if (mine !== turn.current) return;
        setList({ view: group, rows: all });
        setMore(full);
        setError("");
      })
      .catch((problem) => mine === turn.current && setError(problemText(problem)));
  }, [load, group, again]);

  async function next() {
    if (!rows?.length) return;
    const mine = ++turn.current;
    setBusy(true);
    try {
      const page = await load(rows[rows.length - 1].id);
      if (mine !== turn.current) return;
      setList({ view: group, rows: [...rows, ...page] });
      setMore(page.length === PAGE);
    } catch (problem) {
      if (mine === turn.current) setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <SectionHead hint={views.includes("onec") ? `${a.hint} ${a.hintOnec}` : a.hint} />
      <div className="toolbar audit-tools">
        <label className="search">
          <Search aria-hidden="true" />
          <input
            type="search"
            value={text}
            placeholder={a.searchHint}
            aria-label={a.search}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        {/* Сотрудник видит только свои действия: выбирать сотрудника не из кого. */}
        {people.length > 1 && (
          <select
            aria-label={a.actor}
            value={actor}
            onChange={(event) => setActor(event.target.value)}
          >
            <option value="">{a.allActors}</option>
            {people.map((person) => (
              <option key={person.email} value={person.email}>
                {personText(person, people)}
              </option>
            ))}
          </select>
        )}
        {/* Период — 1 выбор: обе даты переносятся на новую строку вместе. */}
        <div className="day-range">
          <label className="day-field">
            <span>{a.dayFrom}</span>
            <input
              type="date"
              value={dayFrom}
              max={dayTo || undefined}
              onChange={(event) => setDayFrom(event.target.value)}
            />
          </label>
          <label className="day-field">
            <span>{a.dayTo}</span>
            <input
              type="date"
              value={dayTo}
              min={dayFrom || undefined}
              onChange={(event) => setDayTo(event.target.value)}
            />
          </label>
        </div>
      </div>
      {(error || rows === null) && <Reading error={error} onRetry={retry} />}
      {rows && rows.length === 0 && (
        <Empty title={a.empty} hint={emptyHint(dayFrom, dayTo, filtered)} />
      )}
      {rows && rows.length > 0 && (
        <div className="rows audit">
          <div className="rows-head" aria-hidden="true">
            <span>{a.columns.time}</span>
            <span>{a.columns.actor}</span>
            <span>{a.columns.action}</span>
            <span>{a.columns.object}</span>
            <span />
          </div>
          <ul className="audit-list">
            {rows.map((row) => (
              <Row key={row.id} row={row} chat={me.menu.includes("chat")} />
            ))}
          </ul>
        </div>
      )}
      {rows && more && (
        <button className="ghost more" type="button" disabled={busy} onClick={() => void next()}>
          {busy ? t.loading : t.more}
        </button>
      )}
    </>
  );
}
