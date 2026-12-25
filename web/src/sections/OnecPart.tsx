import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Copy, KeyRound } from "lucide-react";
import { askFirst } from "../ask";
import { getJson, postJson } from "../api";
import { copyText } from "../messages";
import { formatCount, formatDecimal, formatMoment, secondsBetween } from "../format";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { OnecBase, OnecLoad, OnecOverview, OnecRun, OnecWarehouse } from "../types";
import { ErrorLine, FaultLine, Modal, Reading, Tiles } from "../ui";
import type { Fault } from "../ui";

const API = "/api/v1/console/onec";
// Консоль читает состояние обмена раз в 30 секунд: прогон идёт раз в 15 минут.
const EVERY_MS = 30000;
const o = t.console.onec;

function seconds(value: number | null): string {
  if (value === null) return "—";
  if (value < 60) return o.seconds(formatDecimal(value));
  return o.minutes(Math.floor(value / 60), Math.round(value % 60));
}

function Load(props: { title: string; load: OnecLoad }) {
  const { load } = props;
  return (
    <div className="onec-load">
      <h3 aria-level={2}>{props.title}</h3>
      <Tiles>
        <div className="stat-tile">
          <span>{o.runs}</span>
          <b className="num">{formatCount(load.runs)}</b>
        </div>
        <div className="stat-tile">
          <span>{o.requests}</span>
          <b className="num">{load.measured ? formatCount(load.requests) : "—"}</b>
        </div>
        <div className="stat-tile">
          <span>{o.readTime}</span>
          <b className="num">{load.measured ? seconds(load.read_seconds) : "—"}</b>
        </div>
        <div className="stat-tile">
          <span>{o.slowest}</span>
          <b className="num">{seconds(load.slowest)}</b>
        </div>
      </Tiles>
    </div>
  );
}

function RunRow({ row }: { row: OnecRun }) {
  const refused = row.state === "refused";
  const failed = refused || row.state === "broken";
  const tone = failed ? "state-failed" : row.state === "running" ? "state-working" : "";
  const head = o.columns;
  return (
    <tr>
      <td className="when">{formatMoment(row.started_at)}</td>
      <td className="num" data-title={head.duration}>
        {seconds(secondsBetween(row.started_at, row.finished_at))}
      </td>
      <td data-title={head.mode}>{o.modes[row.mode] ?? row.mode}</td>
      <td className="num" data-title={head.requests}>
        {row.requests === null ? "—" : formatCount(row.requests)}
      </td>
      <td className="num" data-title={head.slowest}>
        {seconds(row.slowest)}
      </td>
      <td className="num" data-title={head.records}>
        {row.records === null ? "—" : formatCount(row.records)}
      </td>
      <td className="num" data-title={head.changes}>
        {formatCount(row.changes)}
      </td>
      <td data-title={head.state}>
        <span>
          <span className={`badge ${tone}`}>{o.states[row.state] ?? row.state}</span>
          {row.built && <small className="muted onec-built">{o.built}</small>}
          {refused && <small className="muted onec-built">{o.refusedHint}</small>}
        </span>
      </td>
    </tr>
  );
}

// Новый ключ: имя, потом ключ 1 раз с кнопкой «Скопировать».
export function IssueWindow(props: { onClose: (changed: boolean) => void }) {
  const [name, setName] = useState("");
  const [base, setBase] = useState<OnecBase>("main");
  const [key, setKey] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // null — ещё не копировали. false — браузер отказал: ключ показан 1 раз, молчать нельзя.
  const [copied, setCopied] = useState<boolean | null>(null);

  async function issue(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      setKey((await postJson<{ name: string; key: string }>(`${API}/tokens`, { name, base })).key);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={key ? o.issued : o.issueTitle} onClose={() => props.onClose(Boolean(key))}>
      {!key ? (
        <form className="form" onSubmit={issue}>
          <label className="field">
            <span>{o.name}</span>
            <input
              value={name}
              maxLength={80}
              required
              onChange={(event) => setName(event.target.value)}
            />
            <small className="form-hint">{o.nameHint}</small>
          </label>
          <label className="field">
            <span>{o.base}</span>
            <select value={base} onChange={(event) => setBase(event.target.value as OnecBase)}>
              {(["main", "second"] as const).map((value) => (
                <option key={value} value={value}>
                  {o.bases[value]}
                </option>
              ))}
            </select>
            <small className="form-hint">{o.baseHint}</small>
          </label>
          {error && <ErrorLine text={error} />}
          <div className="actions">
            <button className="primary" type="submit" disabled={busy || !name.trim()}>
              {o.issue}
            </button>
          </div>
        </form>
      ) : (
        <div className="form">
          <p className="form-hint">{o.issuedHint}</p>
          <code className="onec-key num">{key}</code>
          {copied && (
            <p className="ok-line" role="status">
              {o.copied}
            </p>
          )}
          {copied === false && <ErrorLine text={t.chat.copyFailed} />}
          <div className="actions">
            <button
              className="primary with-icon"
              type="button"
              onClick={() => void copyText(key).then(setCopied)}
            >
              <Copy aria-hidden="true" />
              {o.copy}
            </button>
          </div>
        </div>
      )}
    </Modal>
  );
}

// Раздел консоли «Обмен с 1С» (S63): состояние, нагрузка на 1С, шаги подключения, ключи, прогоны.
export default function OnecPart() {
  const [data, setData] = useState<OnecOverview | null>(null);
  // Склад или ключ, чья запись не прошла: строка стоит у него, а не над всей страницей.
  const [fault, setFault] = useState<Fault>(null);
  // «Повторить» — только для чтения: ошибка кнопки живёт отдельно и таймером не стирается.
  const [lost, setLost] = useState("");
  const [busy, setBusy] = useState(false);
  const [issuing, setIssuing] = useState(false);
  const [turn, setTurn] = useState(0);

  useEffect(() => {
    let active = true;
    const load = () =>
      getJson<OnecOverview>(API)
        .then((answer) => {
          if (!active) return;
          setData(answer);
          setLost("");
        })
        .catch((problem) => active && setLost(problemText(problem)));
    void load();
    const timer = window.setInterval(() => void load(), EVERY_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [turn]);

  async function save(at: string, body?: { docs: OnecWarehouse["docs"] } | { use: string }) {
    setBusy(true);
    try {
      setData(await postJson<OnecOverview>(`${API}/${at}`, body));
      setFault(null);
    } catch (problem) {
      setFault({ at, text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  const tone =
    data?.state === "ok" ? "stage-closed" : data?.state === "never" ? "" : "state-failed";
  return (
    <>
      {(lost || !data) && <Reading error={lost} onRetry={() => setTurn((value) => value + 1)} />}
      {data && (
        <>
          <section className="console-block">
            <p className="onec-state">
              <span className={`badge ${tone}`}>{t.exchangeStates[data.state] ?? data.state}</span>
              <span>{data.at ? o.lastRun(formatMoment(data.at)) : o.noRun}</span>
              {data.interval_minutes !== null && <span>{o.every(data.interval_minutes)}</span>}
            </p>
            <Load title={o.day} load={data.day} />
            <Load title={o.week} load={data.week} />
            {data.slow_limit !== null ? (
              <p className="form-hint">{o.limit(formatDecimal(data.slow_limit))}</p>
            ) : (
              data.week.runs > 0 && <p className="form-hint">{o.notMeasured}</p>
            )}
          </section>
          <section className="console-block">
            <h2>{o.steps}</h2>
            <ol className="onec-steps">
              {o.stepList.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
          </section>
          <section className="console-block">
            <h2>{o.warehouses}</h2>
            <p className="muted">{o.warehousesHint}</p>
            {data.warehouses.length === 0 && <p className="muted">{o.noWarehouses}</p>}
            <ul className="keys">
              {data.warehouses.map((store) => (
                <li key={store.id}>
                  <div>
                    <b>{store.name}</b>
                    <small className="num">
                      {[
                        o.baseOf(o.bases[store.base] ?? store.base),
                        o.warehouseLines(store.lines),
                      ].join(", ")}
                    </small>
                  </div>
                  {store.base === "second" ? (
                    <span className="muted">{o.secondStore}</span>
                  ) : (
                    <select
                      aria-label={store.name}
                      value={store.docs}
                      disabled={busy}
                      onChange={(event) =>
                        void save(`warehouses/${store.id}`, {
                          docs: event.target.value as OnecWarehouse["docs"],
                        })
                      }
                    >
                      {(["", "both", "with", "without"] as const).map((value) => (
                        <option key={value} value={value}>
                          {o.warehouseDocs[value]}
                        </option>
                      ))}
                    </select>
                  )}
                  <FaultLine fault={fault} at={`warehouses/${store.id}`} />
                </li>
              ))}
            </ul>
          </section>
          <section className="console-block">
            <h2>{o.priceTypes}</h2>
            <p className="muted">{o.priceTypesHint}</p>
            {(data.price_types ?? []).length === 0 && <p className="muted">{o.noPriceTypes}</p>}
            <ul className="keys">
              {(data.price_types ?? []).map((kind) => (
                <li key={kind.id}>
                  <div>
                    <b>{kind.name}</b>
                    <small className="num">{o.priceCount(kind.prices)}</small>
                  </div>
                  <select
                    aria-label={kind.name}
                    value={kind.use}
                    disabled={busy}
                    onChange={(event) =>
                      void save(`price-types/${kind.id}`, { use: event.target.value })
                    }
                  >
                    {/* Снять выбор нельзя: «закрыт» и есть «Закупочный». */}
                    {(kind.use ? (["sale", "cost"] as const) : (["", "sale", "cost"] as const)).map(
                      (value) => (
                        <option key={value} value={value}>
                          {o.priceUses[value]}
                        </option>
                      ),
                    )}
                  </select>
                  <FaultLine fault={fault} at={`price-types/${kind.id}`} />
                </li>
              ))}
            </ul>
          </section>
          <section className="console-block">
            <div className="block-head">
              <h2>{o.tokens}</h2>
              <button className="ghost with-icon" type="button" onClick={() => setIssuing(true)}>
                <KeyRound aria-hidden="true" />
                {o.issue}
              </button>
            </div>
            <p className="muted">{o.tokensHint}</p>
            {data.tokens.length === 0 && <p className="muted">{o.noTokens}</p>}
            <ul className="keys">
              {data.tokens.map((token) => (
                <li key={token.id}>
                  <div>
                    <b>{token.name}</b>
                    <small className="num">
                      {[
                        o.baseOf(o.bases[token.base] ?? token.base),
                        o.created(formatMoment(token.created_at)),
                        token.last_seen_at ? o.seen(formatMoment(token.last_seen_at)) : o.neverSeen,
                      ].join(", ")}
                    </small>
                  </div>
                  <span className={`badge ${token.is_active ? "state-on" : ""}`}>
                    {token.is_active ? o.active : o.inactive}
                  </span>
                  <span className="actions">
                    {token.is_active && (
                      <button
                        className="ghost compact"
                        type="button"
                        disabled={busy}
                        onClick={async () => {
                          if (await askFirst(o.offAsk)) void save(`tokens/${token.id}/off`);
                        }}
                      >
                        {o.off}
                      </button>
                    )}
                  </span>
                  <FaultLine fault={fault} at={`tokens/${token.id}/off`} />
                </li>
              ))}
            </ul>
          </section>
          <section className="console-block">
            <h2>{o.runs}</h2>
            {data.runs.length === 0 ? (
              <p className="muted">{o.noRun}</p>
            ) : (
              <div className="report-table-wrap">
                <table className="report-table cards">
                  <thead>
                    <tr>
                      <th>{o.columns.started}</th>
                      <th className="num">{o.columns.duration}</th>
                      <th>{o.columns.mode}</th>
                      <th className="num">{o.columns.requests}</th>
                      <th className="num">{o.columns.slowest}</th>
                      <th className="num">{o.columns.records}</th>
                      <th className="num">{o.columns.changes}</th>
                      <th>{o.columns.state}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.runs.map((row) => (
                      <RunRow key={row.run} row={row} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
      {issuing && (
        <IssueWindow
          onClose={(changed) => {
            setIssuing(false);
            if (changed) setTurn((value) => value + 1);
          }}
        />
      )}
    </>
  );
}
