import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, Search } from "lucide-react";
import { getJson } from "../api";
import { AUDIT_GROUPS, objectText } from "../audit";
import { formatStamp } from "../format";
import { problemText, useDebounced } from "../hooks";
import { useViews } from "../nav";
import { t } from "../strings";
import type { AuditRow } from "../types";
import { Empty, ErrorLine, PageTitle } from "../ui";

const API = "/api/v1/audit";
const PAGE = 50;
const a = t.audit;

// Значение подробностей: строка как есть, остальное — JSON.
function value(item: unknown): string {
  return typeof item === "string" ? item : JSON.stringify(item);
}

function Row({ row }: { row: AuditRow }) {
  const [open, setOpen] = useState(false);
  const details = Object.entries(row.data ?? {});
  const Icon = open ? ChevronDown : ChevronRight;
  return (
    <li className={open ? "audit-row open" : "audit-row"}>
      <button type="button" className="row" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="num audit-time">{formatStamp(row.created_at)}</span>
        <span className="audit-actor">
          <b>{row.actor_name || a.system}</b>
          {row.actor_name && row.actor_name !== row.actor_email && <small>{row.actor_email}</small>}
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
                  <dt>{key}</dt>
                  <dd>{value(item)}</dd>
                </div>
              ))}
            </dl>
          )}
          <p className="muted">
            {row.action}
            {row.ip ? ` · ${a.ip}: ${row.ip}` : ""}
          </p>
        </div>
      )}
    </li>
  );
}

// Раздел «Журнал действий»: группы — представления, фильтры: текст, сотрудник, период.
export default function Audit() {
  const [group, setGroup] = useState("all");
  const [text, setText] = useState("");
  const query = useDebounced(text.trim());
  const [actor, setActor] = useState("");
  const [dayFrom, setDayFrom] = useState("");
  const [dayTo, setDayTo] = useState("");
  const [actors, setActors] = useState<string[]>([]);
  const [rows, setRows] = useState<AuditRow[] | null>(null);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const turn = useRef(0);

  useViews(
    Object.keys(AUDIT_GROUPS).map((key) => ({ key, label: a.views[key as keyof typeof a.views] })),
    group,
    setGroup,
  );

  useEffect(() => {
    let active = true;
    getJson<string[]>(`${API}/actors`)
      .then((list) => active && setActors(list))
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
    load(null)
      .then((page) => {
        if (mine !== turn.current) return;
        setRows(page);
        setMore(page.length === PAGE);
        setError("");
      })
      .catch((problem) => mine === turn.current && setError(problemText(problem)));
  }, [load]);

  async function next() {
    if (!rows?.length) return;
    const mine = ++turn.current;
    setBusy(true);
    try {
      const page = await load(rows[rows.length - 1].id);
      if (mine !== turn.current) return;
      setRows([...rows, ...page]);
      setMore(page.length === PAGE);
    } catch (problem) {
      if (mine === turn.current) setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="section-head">
        <PageTitle />
      </div>
      <p className="muted">{a.hint}</p>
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
        <select
          aria-label={a.actor}
          value={actor}
          onChange={(event) => setActor(event.target.value)}
        >
          <option value="">{a.allActors}</option>
          {actors.map((email) => (
            <option key={email} value={email}>
              {email}
            </option>
          ))}
        </select>
        <label className="day-field">
          <span>{a.dayFrom}</span>
          <input type="date" value={dayFrom} onChange={(event) => setDayFrom(event.target.value)} />
        </label>
        <label className="day-field">
          <span>{a.dayTo}</span>
          <input type="date" value={dayTo} onChange={(event) => setDayTo(event.target.value)} />
        </label>
      </div>
      {error && <ErrorLine text={error} />}
      {rows === null && !error && <p className="muted">{t.loading}</p>}
      {rows && rows.length === 0 && <Empty title={a.empty} hint={a.emptyHint} />}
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
              <Row key={row.id} row={row} />
            ))}
          </ul>
        </div>
      )}
      {more && (
        <button className="ghost more" type="button" disabled={busy} onClick={() => void next()}>
          {busy ? t.loading : t.more}
        </button>
      )}
    </>
  );
}
