import { useEffect, useState } from "react";
import { Plus } from "lucide-react";
import { askFirst } from "../ask";
import { getJson, isChanged, postJson } from "../api";
import {
  firstDay,
  gridFault,
  gridPeriod,
  idleRule,
  monthSpans,
  monthText,
  newRule,
  parseSteps,
  ruleBody,
  ruleLines,
  shownRule,
  withKind,
} from "../bonus";
import { DAY_FIRST, DAY_LAST, DOT, formatMoney } from "../format";
import { freshText, problemText, useAgain } from "../hooks";
import { useStep } from "../place";
import { t } from "../strings";
import { same, windowSaved } from "../typed";
import type { BonusGrid, BonusGrids as Grids, BonusRule, BonusTest } from "../types";
import { ErrorLine, FaultLine, Modal, NoteLine, Reading } from "../ui";
import type { Fault } from "../ui";

const API = "/api/v1/plans";
const b = t.bonus;
const KINDS = ["percent", "steps", "fixed"] as const;
const BASES = ["shipped", "paid", "revenue_1c", "margin_1c"] as const;

// Месяц «ГГГГ-ММ» на n месяцев раньше.
function monthBack(month: string, back: number): string {
  const [year, number] = month.split("-").map(Number);
  const index = year * 12 + number - 1 - back;
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}`;
}

function Choice<T extends string>(props: {
  label: string;
  value: T;
  options: readonly T[];
  names: Record<string, string>;
  onChange: (value: T) => void;
}) {
  return (
    <label className="field">
      <span>{props.label}</span>
      <select value={props.value} onChange={(event) => props.onChange(event.target.value as T)}>
        {props.options.map((option) => (
          <option key={option} value={option}>
            {props.names[option]}
          </option>
        ))}
      </select>
    </label>
  );
}

function NumberField(props: {
  label: string;
  value: string | undefined;
  onChange: (value: string) => void;
}) {
  return (
    <label className="field">
      <span>{props.label}</span>
      <input
        className="num"
        inputMode="decimal"
        value={props.value ?? ""}
        onChange={(event) => props.onChange(event.target.value)}
      />
    </label>
  );
}

// 1 правило сетки: поля общие и поля своего вида.
function RuleCard(props: {
  rule: BonusRule;
  number: number;
  people: Grids["people"];
  onChange: (rule: BonusRule) => void;
  onRemove: () => void;
}) {
  const { rule } = props;
  const set = (patch: Partial<BonusRule>) => props.onChange({ ...rule, ...patch });
  const rates = rule.rates ?? {};
  // Отключённый виден там, где он уже стоит: его ставку можно убрать, новую — не поставить (T62).
  const works = (person: Grids["people"][number]) => person.active !== false;
  const label = (person: Grids["people"][number]) =>
    works(person) ? person.name : b.personOff(person.name);
  const free = props.people.filter((person) => works(person) && !(String(person.id) in rates));
  const names = Object.fromEntries(props.people.map((person) => [person.id, label(person)]));
  const listed = props.people.filter((person) => works(person) || rule.people.includes(person.id));
  return (
    <section className="card-part bonus-rule">
      <div className="bonus-rule-head">
        <h3>{b.rule(props.number)}</h3>
        <button type="button" className="ghost compact" onClick={props.onRemove}>
          {b.removeRule}
        </button>
      </div>
      <div className="bonus-fields">
        <label className="field">
          <span>{b.ruleName}</span>
          <input
            value={rule.name}
            maxLength={80}
            onChange={(event) => set({ name: event.target.value })}
          />
        </label>
        <Choice
          label={b.kind}
          value={rule.kind}
          options={KINDS}
          names={b.kinds}
          onChange={(kind) => props.onChange(withKind(rule, kind))}
        />
        <Choice
          label={b.base}
          value={rule.base}
          options={BASES}
          names={b.bases}
          onChange={(base) => set({ base })}
        />
        {rule.kind === "percent" && (
          <>
            <Choice
              label={b.scope}
              value={rule.scope ?? "own"}
              options={["own", "company"] as const}
              names={b.scopes}
              onChange={(scope) => set({ scope })}
            />
            <NumberField label={b.rate} value={rule.rate} onChange={(rate) => set({ rate })} />
            <NumberField
              label={b.threshold}
              value={rule.threshold}
              onChange={(threshold) => set({ threshold })}
            />
          </>
        )}
        {rule.kind === "steps" && (
          <>
            <Choice
              label={b.unit}
              value={rule.unit ?? "month"}
              options={["month", "order"] as const}
              names={b.units}
              onChange={(unit) => set({ unit })}
            />
            <Choice
              label={b.value}
              value={rule.value ?? "percent"}
              options={["percent", "amount"] as const}
              names={b.values}
              onChange={(value) => set({ value })}
            />
            <label className="field">
              <span>{b.steps}</span>
              <input
                className="num"
                inputMode="decimal"
                value={(rule.steps ?? []).join("/")}
                onChange={(event) => set({ steps: parseSteps(event.target.value) })}
              />
            </label>
          </>
        )}
        {rule.kind === "fixed" && (
          <>
            <Choice
              label={b.event}
              value={rule.event ?? "new_client"}
              options={["new_client", "order"] as const}
              names={b.events}
              onChange={(event) => set({ event })}
            />
            <NumberField
              label={b.amount}
              value={rule.amount}
              onChange={(amount) => set({ amount })}
            />
          </>
        )}
        <NumberField label={b.gate} value={rule.gate} onChange={(gate) => set({ gate })} />
        <NumberField label={b.cap} value={rule.cap} onChange={(cap) => set({ cap })} />
        <Choice
          label={b.who}
          value={rule.who}
          options={["all", "people"] as const}
          names={{ all: b.whoAll, people: b.whoPeople }}
          onChange={(who) => set({ who })}
        />
      </div>
      {rule.who === "people" && (
        <div className="bonus-people">
          {listed.map((person) => (
            <label className="check" key={person.id}>
              <input
                type="checkbox"
                checked={rule.people.includes(person.id)}
                onChange={(event) =>
                  set({
                    people: event.target.checked
                      ? [...rule.people, person.id]
                      : rule.people.filter((id) => id !== person.id),
                  })
                }
              />
              {label(person)}
            </label>
          ))}
        </div>
      )}
      {rule.kind === "percent" && (
        <div className="bonus-rates">
          {Object.entries(rates).map(([person, rate]) => (
            <div className="settings-row plan-group" key={person}>
              <span>{names[Number(person)] ?? person}</span>
              <input
                className="num"
                inputMode="decimal"
                aria-label={`${b.rates}: ${names[Number(person)] ?? person}`}
                value={rate}
                onChange={(event) => set({ rates: { ...rates, [person]: event.target.value } })}
              />
              <button
                type="button"
                className="ghost compact"
                onClick={() =>
                  set({
                    rates: Object.fromEntries(
                      Object.entries(rates).filter(([key]) => key !== person),
                    ),
                  })
                }
              >
                {b.removeRate}
              </button>
            </div>
          ))}
          {free.length > 0 && (
            <select
              className="plan-add"
              aria-label={b.addRate}
              value=""
              onChange={(event) =>
                set({ rates: { ...rates, [event.target.value]: rule.rate ?? "0" } })
              }
            >
              <option value="">{b.addRate}</option>
              {free.map((person) => (
                <option key={person.id} value={person.id}>
                  {person.name}
                </option>
              ))}
            </select>
          )}
        </div>
      )}
      {rule.kind !== "percent" && rule.base === "paid" && <p className="muted hint">{b.settled}</p>}
      {idleRule(rule) && <p className="muted hint">{b.idle}</p>}
    </section>
  );
}

const onlyOne = (data: Grids) => Boolean(data.own) && data.grids.length === 1;

// Правило словами: его видит тот, кто эту сетку не правит.
function RuleText(props: { rule: BonusRule; number: number; names: Record<string, string> }) {
  const [main, ...rest] = ruleLines(props.rule, props.names);
  return (
    <section className="card-part bonus-rule">
      <h3>{props.rule.name || b.rule(props.number)}</h3>
      <p>{main}</p>
      {rest.map((line) => (
        <p className="muted" key={line}>
          {line}
        </p>
      ))}
    </section>
  );
}

// Проверка правил на истории: бонус по месяцам и людям против сетки, что действовала тогда.
function TestBlock(props: { rules: BonusRule[]; today: string }) {
  const month = props.today.slice(0, 7);
  const [from, setFrom] = useState(monthBack(month, 11));
  const [to, setTo] = useState(month);
  const [found, setFound] = useState<{ asked: string; result: BonusTest } | null>(null);
  const [person, setPerson] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const body = {
    rules: props.rules.map(ruleBody),
    month_from: firstDay(from),
    month_to: firstDay(to),
  };
  const asked = JSON.stringify(body);
  // Числа стоят только при тех правилах, по которым посчитаны: после правки ставки таблица
  // показывала прежний бонус как новый (T62, круг 117).
  const result = found?.asked === asked ? found.result : null;

  async function run() {
    const wrong = gridFault(props.rules);
    setError(wrong);
    if (wrong) return;
    setBusy(true);
    try {
      setFound({ asked, result: await postJson<BonusTest>(`${API}/simulate`, body) });
      setPerson(0);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const diff = (row: { bonus: string; current: string }) =>
    formatMoney((Number(row.bonus) - Number(row.current)).toFixed(2));
  const months = result ? result.rows.filter((row) => !person || row.owner_id === person) : [];
  return (
    <section className="card-part">
      <h3>{b.test}</h3>
      <p className="muted">{b.testHint}</p>
      <div className="bonus-fields">
        <label className="field">
          <span>{b.from}</span>
          <input
            type="month"
            value={from}
            min={DAY_FIRST.slice(0, 7)}
            max={to}
            onChange={(event) => setFrom(event.target.value)}
          />
        </label>
        <label className="field">
          <span>{b.to}</span>
          <input
            type="month"
            value={to}
            min={from}
            max={month}
            onChange={(event) => setTo(event.target.value)}
          />
        </label>
      </div>
      <div className="bonus-actions">
        <button className="ghost compact" type="button" disabled={busy} onClick={run}>
          {busy ? b.running : b.run}
        </button>
      </div>
      {error && <ErrorLine text={error} />}
      {found && !result && !busy && <p className="muted">{b.stale}</p>}
      {result && result.people.length === 0 && <p className="muted">{b.noResult}</p>}
      {result?.no_plan && result.no_plan.length > 0 && (
        <p className="muted">{b.noPlan(monthSpans(result.no_plan))}</p>
      )}
      {result && result.people.length > 0 && (
        <>
          <div className="report-table-wrap">
            <table className="report-table bonus-test">
              <thead>
                <tr>
                  <th>{b.person}</th>
                  <th className="num">{b.newGrid}</th>
                  <th className="num">{b.current}</th>
                  <th className="num">{b.diff}</th>
                </tr>
              </thead>
              <tbody>
                {result.people.map((row) => (
                  <tr key={row.owner_id}>
                    <td>
                      <button
                        type="button"
                        className="link"
                        aria-pressed={person === row.owner_id}
                        onClick={() => setPerson(person === row.owner_id ? 0 : row.owner_id)}
                      >
                        {row.owner}
                      </button>
                    </td>
                    <td className="num" data-label={b.newGrid}>
                      {formatMoney(row.bonus)}
                    </td>
                    <td className="num" data-label={b.current}>
                      {formatMoney(row.current)}
                    </td>
                    <td className="num" data-label={b.diff}>
                      {diff(row)}
                    </td>
                  </tr>
                ))}
                <tr className="total">
                  <td>{b.total}</td>
                  <td className="num" data-label={b.newGrid}>
                    {formatMoney(result.total.bonus)}
                  </td>
                  <td className="num" data-label={b.current}>
                    {formatMoney(result.total.current)}
                  </td>
                  <td className="num" data-label={b.diff}>
                    {diff(result.total)}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div className="report-table-wrap">
            <table className="report-table bonus-test bonus-months">
              <thead>
                <tr>
                  <th>{b.month}</th>
                  <th>{b.person}</th>
                  <th className="num">{b.newGrid}</th>
                  <th className="num">{b.current}</th>
                  <th>{b.parts}</th>
                </tr>
              </thead>
              <tbody>
                {months.map((row) => (
                  <tr key={`${row.month}-${row.owner_id}`}>
                    <td>{monthText(row.month)}</td>
                    <td>{row.owner}</td>
                    <td className="num" data-label={b.newGrid}>
                      {formatMoney(row.bonus)}
                    </td>
                    <td className="num" data-label={b.current}>
                      {formatMoney(row.current)}
                    </td>
                    <td data-label={b.parts}>
                      {row.parts
                        .filter((part) => Number(part.amount))
                        .map(
                          (part) =>
                            `${part.name || b.rule(part.rule)}: ${formatMoney(part.amount)}`,
                        )
                        .join("; ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

// Сетки бонусов (S59, D-105): РОП правит черновик и проверяет его на истории; директор вводит
// сетку в работу с месяца. Менеджер видит сетку в работе.
export default function BonusGrids(props: { today: string; onClose: (changed: boolean) => void }) {
  const [data, setData] = useState<Grids | null>(null);
  const [open, setOpen] = useState<BonusGrid | "new" | null>(null);
  const [name, setName] = useState("");
  const [rules, setRules] = useState<BonusRule[]>([]);
  const [since, setSince] = useState(props.today.slice(0, 7));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Отказ кнопки из строки списка стоит в этой строке: внизу окна его не видно.
  const [fault, setFault] = useState<Fault>(null);
  const [again, retry] = useAgain(setError);
  const [note, setNote] = useState("");
  const [changed, setChanged] = useState(false);

  async function load() {
    const next = await getJson<Grids>(`${API}/grids`);
    setData(next);
    return next;
  }

  useEffect(() => {
    let active = true;
    getJson<Grids>(`${API}/grids`)
      .then((next) => {
        if (!active) return;
        setData(next);
        // У менеджера сетка 1: список из 1 строки только прибавлял нажатие.
        if (onlyOne(next)) show(next.grids[0]);
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [again]);

  // С чего начинается форма: у новой сетки — 1 пустое правило.
  const start = (grid: BonusGrid | "new") =>
    grid === "new"
      ? { name: b.newName, rules: [newRule("percent")] }
      : { name: grid.name, rules: grid.rules.map(shownRule) };

  function show(grid: BonusGrid | "new") {
    const form = start(grid);
    setOpen(grid);
    setName(form.name);
    setRules(form.rules);
    setError("");
    setFault(null);
    setNote("");
  }

  async function act(work: () => Promise<BonusGrid | null>, done: string, at = "") {
    setBusy(true);
    setError("");
    setFault(null);
    setNote("");
    try {
      const grid = await work();
      await load();
      if (grid) show(grid);
      else setOpen(null);
      setNote(done);
      windowSaved();
      if (grid?.status !== "draft") setChanged(true);
    } catch (problem) {
      // Сетку изменил кто-то другой: список уже свежий. Ничего не набрано — свежая и сама сетка.
      const typed = grid !== null && !same(rules, grid.rules.map(shownRule));
      const next = isChanged(problem) ? await load().catch(() => null) : null;
      const fresh = next?.grids.find((item) => item.id === grid?.id);
      if (fresh && !typed && name === grid?.name) {
        show(fresh);
        setError(freshText(problem));
      } else if (at) setFault({ at, text: problemText(problem) });
      else setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const typed = () => open !== null && !same({ name, rules }, start(open));
  // «К списку сеток» и «Назад» телефона. Набранное раньше пропадало без вопроса (T62, круг 104).
  async function toList(): Promise<boolean> {
    if (busy) return false;
    if (typed() && !(await askFirst(b.leave))) return false;
    setOpen(null);
    setError("");
    setNote("");
    return true;
  }
  useStep(open !== null && !(data && onlyOne(data)), toList);

  const grid = open === "new" ? null : open;
  // Версия сетки, которую человек видит (D-236).
  const write = () =>
    postJson<BonusGrid>(
      grid ? `${API}/grids/${grid.id}` : `${API}/grids`,
      { name, rules: rules.map(ruleBody) },
      grid?.updated_at,
    );
  // Сервер отказал бы 1 словом на всю сетку: правило и поле называем сами.
  const faulty = () => {
    const wrong = gridFault(rules);
    if (wrong) {
      setNote("");
      setError(wrong);
    }
    return wrong !== "";
  };
  const save = () => {
    if (!faulty()) void act(write, data?.can_activate ? b.saved : b.savedWaits);
  };
  const edit = Boolean(data?.can_edit) && (open === "new" || grid?.status === "draft");
  // Черновик открыл тот, кто вводит сетку в работу: это и есть главная кнопка окна (T62, круг 78).
  const starts = grid?.status === "draft" && Boolean(data?.can_activate);
  const names = Object.fromEntries(
    (data?.people ?? []).map((person) => [
      person.id,
      person.active === false ? b.personOff(person.name) : person.name,
    ]),
  );
  const running = data?.grids.find((item) => item.status === "active");
  const activate = async () => {
    const month = monthText(firstDay(since));
    if (edit && faulty()) return;
    if (!(await askFirst(b.startAsk(name.trim() || grid!.name, month, running?.name ?? ""))))
      return;
    await act(async () => {
      // Несохранённая правка черновика входит в работу вместе с ним.
      const seen = edit ? (await write()).updated_at : grid!.updated_at;
      const body = { since: firstDay(since) };
      return postJson<BonusGrid>(`${API}/grids/${grid!.id}/activate`, body, seen);
    }, b.activated(month));
  };
  return (
    <Modal title={b.title} onClose={() => props.onClose(changed)} wide sticky unsaved={typed()}>
      {!data?.own && <p className="muted">{b.hint}</p>}
      {!data && <Reading error={error} onRetry={retry} />}
      {data && !data.can_edit && <p className="muted">{data.own ? b.readOwn : b.readOnly}</p>}
      {data && !open && (
        <>
          {data.grids.length === 0 && (
            <p className="muted">{data.can_edit ? b.none : data.own ? b.noneOwn : b.noneRead}</p>
          )}
          <ul className="bonus-grids">
            {data.grids.map((item) => (
              <li key={item.id} className="card-part">
                <div>
                  <b>{item.name}</b>
                  {item.waits && <span className="badge status-active">{b.waits}</span>}
                  <p className="muted">
                    {gridPeriod(item)}
                    {DOT}
                    {b.rulesCount(item.rules.length)}
                    {item.activated_by && `${DOT}${b.startedBy(item.activated_by)}`}
                  </p>
                </div>
                <div className="bonus-actions">
                  <button
                    type="button"
                    className={item.waits ? "primary compact" : "ghost compact"}
                    onClick={() => show(item)}
                  >
                    {b.open}
                  </button>
                  {data.can_edit && (
                    <button
                      type="button"
                      className="ghost compact"
                      disabled={busy}
                      onClick={() =>
                        act(
                          () => postJson<BonusGrid>(`${API}/grids/${item.id}/copy`),
                          b.copied,
                          `grid/${item.id}`,
                        )
                      }
                    >
                      {b.copy}
                    </button>
                  )}
                  {data.can_edit && item.status === "draft" && (
                    <button
                      type="button"
                      className="ghost compact"
                      disabled={busy}
                      onClick={async () => {
                        if (!(await askFirst(b.removeAsk(item.name)))) return;
                        void act(
                          async () => {
                            await postJson(`${API}/grids/${item.id}/delete`);
                            return null;
                          },
                          b.removed,
                          `grid/${item.id}`,
                        );
                      }}
                    >
                      {b.remove}
                    </button>
                  )}
                </div>
                <FaultLine fault={fault} at={`grid/${item.id}`} />
              </li>
            ))}
          </ul>
          {data.can_edit && (
            <div className="actions">
              <button
                className={
                  data.grids.some((item) => item.waits) ? "ghost compact" : "primary compact"
                }
                type="button"
                onClick={() => show("new")}
              >
                {b.create}
              </button>
            </div>
          )}
        </>
      )}
      {data && open && (
        <>
          {!onlyOne(data) && (
            <p className="bonus-back">
              <button type="button" className="link" disabled={busy} onClick={() => void toList()}>
                {b.back}
              </button>
            </p>
          )}
          {grid && <p className="muted">{gridPeriod(grid)}</p>}
          {edit ? (
            <label className="field">
              <span>{b.name}</span>
              <input
                value={name}
                maxLength={120}
                onChange={(event) => setName(event.target.value)}
              />
            </label>
          ) : (
            <h3>{name}</h3>
          )}
          {rules.map((rule, index) =>
            edit ? (
              <RuleCard
                key={index}
                rule={rule}
                number={index + 1}
                people={data.people}
                onChange={(next) =>
                  setRules(rules.map((item, place) => (place === index ? next : item)))
                }
                onRemove={() => setRules(rules.filter((_, place) => place !== index))}
              />
            ) : (
              <RuleText key={index} rule={rule} number={index + 1} names={names} />
            ),
          )}
          {/* Новое правило встаёт под прежними: кнопка стоит там же, а не в полосе «Сохранить». */}
          {edit && (
            <button
              type="button"
              className="ghost compact with-icon"
              onClick={() => setRules([...rules, newRule("percent")])}
            >
              <Plus aria-hidden="true" />
              {b.addRule}
            </button>
          )}
          {data.can_edit && <TestBlock rules={rules} today={props.today} />}
          {starts && (
            <div className="bonus-actions">
              <label className="field">
                <span>{b.since}</span>
                <input
                  type="month"
                  value={since}
                  min={props.today.slice(0, 7)}
                  max={DAY_LAST.slice(0, 7)}
                  onChange={(event) => setSince(event.target.value)}
                />
              </label>
            </div>
          )}
        </>
      )}
      {data && error && <ErrorLine text={error} />}
      <NoteLine note={note ? { ok: true, text: note } : null} />
      {data && open && (edit || starts) && (
        <div className="actions">
          {edit && (
            <button
              className={starts ? "ghost compact" : "primary compact"}
              type="button"
              disabled={busy}
              onClick={save}
            >
              {b.save}
            </button>
          )}
          {starts && (
            <button
              className="primary compact"
              type="button"
              disabled={busy || !since}
              onClick={activate}
            >
              {b.activate}
            </button>
          )}
        </div>
      )}
    </Modal>
  );
}
