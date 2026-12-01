import { useEffect, useRef, useState } from "react";
import { getJson } from "../api";
import { problemText } from "../hooks";
import { useViews } from "../nav";
import { formatMetric, PERIODS, periodOf } from "../reports";
import type { Preset } from "../reports";
import { t } from "../strings";
import type { ReportBar, ReportPanel, ReportSetup, ReportTable } from "../types";
import { Empty, ErrorLine } from "../ui";

const API = "/api/v1/reports";
const r = t.reports;

// Подпись полосы: срок долга, класс ABC, статус ритма, источник лида.
function barLabel(bar: string, key: string): string {
  if (bar === "debt_ages") return t.debtAges[key] ?? key;
  if (bar === "rhythm") return t.rhythmStatus[key] ?? key;
  if (bar === "sources") return t.dealSources[key] ?? key;
  return key;
}

// Полосы: 1 цвет (величина), подпись и число рядом с полосой. Таблица ниже даёт те же числа.
function Bars({ bar }: { bar: ReportBar }) {
  const values = bar.items.map((item) => Number(item.value) || 0);
  const top = Math.max(...values, 0);
  return (
    <section className="report-part">
      <h2>{r.bars[bar.key] ?? bar.key}</h2>
      <ul className="report-bars">
        {bar.items.map((item, index) => (
          <li key={item.key} title={formatMetric(bar.kind, item.value)}>
            <span className="report-bar-label">
              {barLabel(bar.key, item.key)}
              {item.count !== undefined && <small>{r.clients(item.count)}</small>}
            </span>
            <span className="report-bar-track" aria-hidden="true">
              <i style={{ width: top ? `${(values[index] / top) * 100}%` : "0" }} />
            </span>
            <b className="num">{formatMetric(bar.kind, item.value)}</b>
          </li>
        ))}
      </ul>
    </section>
  );
}

function cell(key: string, kind: string, value: unknown): string {
  if (key === "owner") return String(value || r.noOwner);
  if (key === "source") return t.dealSources[String(value)] ?? String(value);
  return formatMetric(kind, value);
}

function Table({ table }: { table: ReportTable }) {
  if (table.rows.length === 0) return null;
  return (
    <section className="report-part">
      <h2>{r.tables[table.key] ?? table.key}</h2>
      <div className="report-table-wrap">
        <table className="report-table">
          <thead>
            <tr>
              {table.columns.map((column) => (
                <th key={column.key} className={column.kind === "text" ? "" : "num"}>
                  {r.columns[column.key] ?? t.reportMetrics[column.key] ?? column.key}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map((row, index) => (
              <tr key={index}>
                {table.columns.map((column) => (
                  <td key={column.key} className={column.kind === "text" ? "" : "num"}>
                    {cell(column.key, column.kind, row[column.key])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

// Раздел «Отчёты»: панели по ролям — представления; период и режим документов — фильтры.
export default function Reports() {
  const [setup, setSetup] = useState<ReportSetup | null>(null);
  const [panel, setPanel] = useState("");
  const [preset, setPreset] = useState<Preset>("month");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [docs, setDocs] = useState("");
  const [data, setData] = useState<ReportPanel | null>(null);
  const [error, setError] = useState("");
  const ask = useRef(0);

  useEffect(() => {
    let active = true;
    getJson<ReportSetup>(`${API}/setup`)
      .then((answer) => {
        if (!active) return;
        setSetup(answer);
        setPanel(answer.panels[0] ?? "");
        const period = periodOf("month", answer.today);
        setFrom(period.from);
        setTo(period.to);
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, []);

  useViews(
    setup ? setup.panels.map((key) => ({ key, label: t.reportPanels[key] ?? key })) : null,
    panel,
    setPanel,
  );

  // Ответ старого запроса не перекрывает новый.
  useEffect(() => {
    if (!panel || !from || !to) return;
    const mine = ++ask.current;
    getJson<ReportPanel>(`${API}/${panel}`, { day_from: from, day_to: to, docs })
      .then((answer) => {
        if (mine !== ask.current) return;
        setData(answer);
        setError("");
      })
      .catch((problem) => mine === ask.current && setError(problemText(problem)));
  }, [panel, from, to, docs]);

  function choose(next: Preset) {
    setPreset(next);
    if (next !== "custom" && setup) {
      const period = periodOf(next, setup.today);
      setFrom(period.from);
      setTo(period.to);
    }
  }

  const withDocs = setup?.docs_panels.includes(panel) ?? false;
  const shown = data && data.panel === panel ? data : null;
  const empty = shown && shown.tiles.every((tile) => !tile.value);
  return (
    <>
      <div className="section-head">
        <h1>{t.menu.reports}</h1>
      </div>
      <p className="muted hint-line">{r.hint}</p>
      {setup && setup.panels.length === 0 && <Empty title={r.noPanels} />}
      {setup && panel && (
        <div className="toolbar report-tools">
          {panel !== "debts" && (
            <select
              aria-label={r.period}
              value={preset}
              onChange={(event) => choose(event.target.value as Preset)}
            >
              {PERIODS.map((key) => (
                <option key={key} value={key}>
                  {r.periods[key]}
                </option>
              ))}
            </select>
          )}
          {panel !== "debts" && preset === "custom" && (
            <>
              <label className="day-field">
                <span>{r.dayFrom}</span>
                <input type="date" value={from} onChange={(event) => setFrom(event.target.value)} />
              </label>
              <label className="day-field">
                <span>{r.dayTo}</span>
                <input type="date" value={to} onChange={(event) => setTo(event.target.value)} />
              </label>
            </>
          )}
          {withDocs && (
            <select
              aria-label={r.docs}
              value={docs}
              onChange={(event) => setDocs(event.target.value)}
            >
              <option value="">{r.docsAll}</option>
              <option value="with">{t.orderDocs.with}</option>
              <option value="without">{t.orderDocs.without}</option>
            </select>
          )}
        </div>
      )}
      {panel === "debts" && <p className="muted">{r.debtsToday}</p>}
      {error && <ErrorLine text={error} />}
      {!shown && !error && setup && setup.panels.length > 0 && <p className="muted">{t.loading}</p>}
      {shown && (
        <>
          <div className="stat-tiles">
            {shown.tiles.map((tile) => (
              <div className="stat-tile" key={tile.key}>
                <span>{t.reportMetrics[tile.key] ?? tile.key}</span>
                <b className="num">{formatMetric(tile.kind, tile.value)}</b>
              </div>
            ))}
          </div>
          {empty && <p className="muted">{r.noData}</p>}
          {shown.bars.map((bar) => (
            <Bars key={bar.key} bar={bar} />
          ))}
          {shown.tables.map((table) => (
            <Table key={table.key} table={table} />
          ))}
        </>
      )}
    </>
  );
}
