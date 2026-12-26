import { FileDown, Percent, Target } from "lucide-react";
import { Fragment, useContext, useEffect, useRef, useState } from "react";
import { getJson, postFile } from "../api";
import type { Me } from "../api";
import {
  problemText,
  SLOW_PULSE_MS,
  useAgain,
  usePhone,
  usePulse,
  useSize,
  useToday,
} from "../hooks";
import { planMonth, tilePlace } from "../dayViews";
import { OnecSince, OpenSection, useViews, StartView } from "../nav";
import { useKept } from "../place";
import { saveFile } from "../papers";
import { monthName } from "../format";
import {
  asCards,
  blankCell,
  cellText,
  clientOf,
  fileLabels,
  formatMetric,
  formatTile,
  headLabel,
  itemLabel,
  nothingIn,
  orderIds,
  PERIODS,
  periodOf,
  TEXT_KINDS,
} from "../reports";
import type { Preset, ReportRow } from "../reports";
import { t } from "../strings";
import type { ReportBar, ReportPanel, ReportSetup, ReportTable } from "../types";
import { DayField, Empty, ErrorLine, ListMore, OnecLate, Reading, SectionHead, Tiles } from "../ui";
import BonusGrids from "./BonusGrids";
import ClientName from "./ClientName";
import ForecastAnalysisBlock from "./ForecastAnalysis";
import OrderName from "./OrderName";
import PlanWindow from "./PlanWindow";

const API = "/api/v1/reports";
const r = t.reports;

// Полосы: 1 цвет (величина), подпись и число рядом с полосой. Таблица ниже даёт те же числа.

function Bars({ bar }: { bar: ReportBar }) {
  const values = bar.items.map((item) => Number(item.value) || 0);
  const top = Math.max(...values, 0);
  if (values.length === 0) return null;
  return (
    <section className="report-part">
      <h2>{r.bars[bar.key] ?? bar.key}</h2>
      <ul className="report-bars">
        {bar.items.map((item, index) => (
          <li key={item.key} title={formatMetric(bar.kind, item.value)}>
            <span className="report-bar-label">
              {itemLabel(bar.key, item.key)}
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

// Ячейка таблицы: номер заказа и имя клиента открывают свою карточку, остальное — текст.
function Cell({ column, row }: { column: ReportTable["columns"][number]; row: ReportRow }) {
  const value = row[column.key];
  const client = clientOf(column.key, row);
  if (client) return <ClientName id={client.id} name={client.name} />;
  const ids = orderIds(column.key, value);
  if (!ids) {
    // Сотрудник без имени назван почтой. Она не держит ширину: перед «@» строка переносится,
    // и последняя колонка не уходит за край (T62, круг 47).
    const [name, ...host] = cellText(column.key, column.kind, value).split(/(?=@)/);
    return (
      <>
        {name}
        {host.length > 0 && <wbr />}
        {host.join("")}
      </>
    );
  }
  return ids.map((id, place) => (
    <Fragment key={id}>
      {place > 0 && ", "}
      <OrderName id={id} text={String(id)} />
    </Fragment>
  ));
}

function Table({ table, exported }: { table: ReportTable; exported: boolean }) {
  // Телефон: строка — карточка. 300 карточек подряд прятали следующую таблицу (T62).
  const phone = usePhone();
  const [size, more] = useSize(table.key);
  if (table.rows.length === 0) return null;
  const rows = phone ? table.rows.slice(0, size) : table.rows;
  return (
    <section className="report-part">
      <h2>{r.tables[table.key] ?? table.key}</h2>
      {table.total > table.rows.length && (
        <p className="muted num">{r.cut(table.rows.length, table.total, exported)}</p>
      )}
      <div className="report-table-wrap">
        <table className={asCards(table.columns) ? "report-table cards" : "report-table"}>
          <thead>
            <tr>
              {table.columns.map((column) => (
                <th key={column.key} className={TEXT_KINDS.has(column.kind) ? "" : "num"}>
                  {headLabel(column.key)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={index}>
                {table.columns.map((column) => (
                  <td
                    key={column.key}
                    className={[
                      TEXT_KINDS.has(column.kind) ? "" : "num",
                      blankCell(table.key, row[column.key]) ? "blank" : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    data-title={headLabel(column.key)}
                  >
                    <Cell column={column} row={row} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {/* Строки уже на экране браузера: читать нечего, отказа нет. */}
      <ListMore
        shown={rows.length}
        total={table.rows.length}
        size={size}
        onMore={more}
        error=""
        onRetry={more}
      />
    </section>
  );
}

// Правило расчёта панели. Стоит в подсказке раздела: на телефоне она свёрнута (T62).
const PANEL_HINTS: Record<string, string> = {
  plan: r.bonusHint,
  mine: r.bonusHint,
  agents: r.agentsHint,
  forecast: r.forecastHint,
  purchase: r.purchaseHint,
  market: r.marketHint,
  payments: r.paymentsHint,
  reconcile: r.reconcileHint,
};

// Числа панели плитками. Число из другого раздела открывает свой список (D-200).
function TileSet({ tiles, me }: { tiles: ReportPanel["tiles"]; me: Me }) {
  const openSection = useContext(OpenSection);
  return (
    <Tiles>
      {tiles.map((tile) => {
        const body = (
          <>
            <span>{t.reportMetrics[tile.key] ?? tile.key}</span>
            <b className="num">{formatTile(tile.kind, tile.value)}</b>
          </>
        );
        const place = tilePlace(tile.key, me.menu, me.actions);
        return place && place[0] !== "reports" ? (
          <button
            className="stat-tile"
            type="button"
            key={tile.key}
            onClick={() => openSection(...place)}
          >
            {body}
          </button>
        ) : (
          <div className="stat-tile" key={tile.key}>
            {body}
          </div>
        );
      })}
    </Tiles>
  );
}

// Клиент без деятельности стоит в «Рынке» без сегмента: отчёт говорит почему и ведёт к карточкам
// (T62, круг 115).
function NoSegment({ tiles, me }: { tiles: ReportPanel["tiles"]; me: Me }) {
  const openSection = useContext(OpenSection);
  const share = tiles.find((tile) => tile.key === "segmented_share")?.value;
  if (share == null || Number(share) >= 100) return null;
  const place = tilePlace("segmented_share", me.menu, me.actions);
  return (
    <p className="muted hint">
      {r.noSegmentWhy}{" "}
      {place && (
        <button className="link" type="button" onClick={() => openSection(...place)}>
          {r.noSegmentOpen}
        </button>
      )}
    </p>
  );
}

// План и бонус считаются за месяц, а остальные «Мои показатели» — за выбранный период. Рядом «Этот
// год» и бонус за декабрь читались как 1 период (T62, круг 116).
const MONTHLY = new Set([
  ...["plan_status", "plan_sum", "completion", "plan_new", "new_clients", "bonus"],
]);

// Раздел «Отчёты»: панели по ролям — представления; период и режим документов — фильтры.
export default function Reports({ me }: { me: Me }) {
  const [setup, setSetup] = useState<ReportSetup | null>(null);
  // Панель, которую назвали адрес страницы или плитка дня.
  const start = useContext(StartView);
  // Плитка дня открывает план сразу на его месяце.
  const [planned, setPlanned] = useState(() => planMonth(start));
  // «grids» — плитка о сетке бонусов: окно сеток открывается сразу (T62, круг 78).
  const bonus = start === "grids";
  const wanted = useRef(planned || bonus ? "plan" : start);
  const [panel, setPanel] = useState("");
  const [preset, setPreset] = useKept<Preset>("reports.preset", "month");
  const [from, setFrom] = useKept("reports.from", "");
  const [to, setTo] = useKept("reports.to", "");
  const [docs, setDocs] = useKept("reports.docs", "");
  const [data, setData] = useState<ReportPanel | null>(null);
  // Отчёт и файл ошибаются отдельно: «Повторить» читает отчёт, а не сохраняет файл.
  const [lost, setLost] = useState("");
  const [again, retry] = useAgain(setLost);
  const [readAgain, retryPanel] = useAgain(setLost);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [dialog, setDialog] = useState<"" | "plan" | "rules">(
    planned ? "plan" : bonus ? "rules" : "",
  );
  const [turn, setTurn] = useState(0);
  const ask = useRef(0);
  // Период, который выбран сейчас: новый день сдвигает «Этот месяц», а свой период стоит.
  const chosen = useRef<Preset>(preset);
  const now = useToday();
  usePulse(() => setTurn((value) => value + 1), SLOW_PULSE_MS);

  useEffect(() => {
    let active = true;
    getJson<ReportSetup>(`${API}/setup`)
      .then((answer) => {
        if (!active) return;
        setSetup(answer);
        const first = answer.panels.find((name) => name === wanted.current) ?? answer.panels[0];
        setPanel((open) => (open && answer.panels.includes(open) ? open : (first ?? "")));
        if (chosen.current === "custom") return;
        const period = periodOf(chosen.current, answer.today);
        setFrom(period.from);
        setTo(period.to);
      })
      .catch((problem) => active && setLost(problemText(problem)));
    return () => {
      active = false;
    };
  }, [again, now, setFrom, setTo]);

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
        setLost("");
        setError("");
      })
      .catch((problem) => mine === ask.current && setLost(problemText(problem)));
  }, [panel, from, to, docs, turn, readAgain]);

  function closed(changed: boolean) {
    setDialog("");
    setPlanned(null);
    if (changed) setTurn((value) => value + 1);
  }

  function choose(next: Preset) {
    setPreset(next);
    chosen.current = next;
    if (next !== "custom" && setup) {
      const period = periodOf(next, setup.today);
      setFrom(period.from);
      setTo(period.to);
    }
  }

  const onecSince = useContext(OnecSince);
  const withDocs = setup?.docs_panels.includes(panel) ?? false;
  const dated = !(setup?.undated_panels.includes(panel) ?? false);
  const shown = data && data.panel === panel ? data : null;

  // Выгрузка в Excel: те же числа, что на экране; журнал записывает выгрузку.
  async function download() {
    if (!shown) return;
    setSaving(true);
    try {
      const title = t.reportPanels[shown.panel] ?? shown.panel;
      const file = await postFile(`${API}/${shown.panel}/file`, {
        day_from: shown.start,
        day_to: shown.end,
        docs: shown.docs,
        labels: fileLabels(shown, title, dated, shown.docs, onecSince),
      });
      saveFile(file.blob, file.name);
      setError("");
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setSaving(false);
    }
  }
  const empty = shown !== null && nothingIn(shown);
  const mine = shown?.panel === "mine";
  const monthly = mine ? shown.tiles.filter((tile) => MONTHLY.has(tile.key)) : [];
  // Цель есть только по новым клиентам — план у человека есть.
  const hasPlan = monthly.some((tile) => tile.key === "plan_status");
  const tables = shown?.tables.map((table) => (
    <Table key={table.key} table={table} exported={setup?.export ?? false} />
  ));
  return (
    <>
      <SectionHead
        hint={[
          r.hint,
          panel && !dated ? r.onDayHint : "",
          PANEL_HINTS[panel] ?? "",
          shown?.tiles.some((tile) => tile.key === "margin_1c") ? r.marginHint : "",
        ].filter(Boolean)}
      >
        {setup?.export && shown && (
          <button
            type="button"
            className="ghost with-icon tight slim"
            title={r.export}
            disabled={saving}
            onClick={() => void download()}
          >
            <FileDown size={16} aria-hidden="true" />
            <span>{saving ? r.exporting : r.export}</span>
          </button>
        )}
      </SectionHead>
      <OnecLate what="reports" />
      {setup && setup.panels.length === 0 && <Empty title={r.noPanels} />}
      {setup && panel && (
        <div className="toolbar report-tools">
          {dated && (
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
          {dated && preset === "custom" && (
            <div className="day-range">
              <DayField label={r.dayFrom} value={from} max={to} onChange={setFrom} />
              <DayField label={r.dayTo} value={to} min={from} onChange={setTo} />
            </div>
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
          {shown && shown.panel === "plan" && (
            <button type="button" className="ghost with-icon" onClick={() => setDialog("plan")}>
              <Target size={16} aria-hidden="true" />
              {r.planOpen}
            </button>
          )}
          {shown && (shown.panel === "plan" || shown.panel === "mine") && (
            <button type="button" className="ghost with-icon" onClick={() => setDialog("rules")}>
              <Percent size={16} aria-hidden="true" />
              {r.rulesOpen}
            </button>
          )}
        </div>
      )}
      {dialog === "plan" && setup && (planned || shown) && (
        <PlanWindow
          month={planned ?? `${shown?.end.slice(0, 8)}01`}
          today={setup.today}
          onClose={closed}
        />
      )}
      {dialog === "rules" && setup && <BonusGrids today={setup.today} onClose={closed} />}
      {error && <ErrorLine text={error} />}
      {(lost || (!shown && setup?.panels.length !== 0)) && (
        <Reading error={lost} onRetry={setup ? retryPanel : retry} />
      )}
      {shown && (
        <>
          {shown.tiles.some((tile) => tile.key === "plan_status" && tile.value === "changed") && (
            <p className="muted">{t.plans.changedHint}</p>
          )}
          {mine ? (
            <>
              <section className="report-part">
                <h2>{r.mineMonth(monthName(shown.end))}</h2>
                <TileSet tiles={monthly.filter((tile) => tile.value !== null)} me={me} />
                {/* Прочерк не говорил, чего нет: плана, сетки или данных. */}
                {monthly
                  .filter((tile) => tile.value === null && r.mineNone[tile.key])
                  .filter((tile) => tile.key !== "plan_sum" || !hasPlan)
                  .map((tile) => (
                    <p className="muted hint" key={tile.key}>
                      {r.mineNone[tile.key]}
                    </p>
                  ))}
              </section>
              {tables}
              <section className="report-part">
                <h2>{r.minePeriod}</h2>
                <TileSet tiles={shown.tiles.filter((tile) => !MONTHLY.has(tile.key))} me={me} />
              </section>
            </>
          ) : (
            <TileSet tiles={shown.tiles} me={me} />
          )}
          {empty && (
            <p className="muted">
              {dated ? r.noData : r.noDataYet}{" "}
              {dated && preset === "month" && (
                <button type="button" className="link" onClick={() => choose("last_month")}>
                  {r.showLastMonth}
                </button>
              )}
            </p>
          )}
          {shown.panel === "market" && <NoSegment tiles={shown.tiles} me={me} />}
          {shown.panel === "forecast" && <ForecastAnalysisBlock />}
          {!empty && shown.bars.map((bar) => <Bars key={bar.key} bar={bar} />)}
          {!mine && tables}
        </>
      )}
    </>
  );
}
