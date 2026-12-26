import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { askFirst } from "../ask";
import { getJson, postJson } from "../api";
import { backupBadge, backupLine, backupProblem } from "../backups";
import { faultPlace, myBuild } from "../faults";
import { DOT, clockOptions, formatMoment, formatStamp } from "../format";
import { problemText, useAgain, useTypedText } from "../hooks";
import { t } from "../strings";
import type {
  AgentPolicy,
  BackupState,
  ChatChannels,
  JobsState,
  LoginAlerts,
  ScreenFaults,
  SecretRow,
  VoiceState,
} from "../types";
import {
  ErrorLine,
  FaultLine,
  ForeignTypes,
  KeptOption,
  LongText,
  Modal,
  PasswordField,
  Reading,
  SectionHead,
  SectionLink,
  TextField,
} from "../ui";
import type { Fault } from "../ui";
import { SummaryBlock } from "./SummaryBlock";
import OnecPart from "./OnecPart";
import { useViews, useStartView } from "../nav";
import { EffortField, ModelField } from "./EngineFields";

const API = "/api/v1/console/secrets";
type Rows = { items: SecretRow[] };

function KeyForm(props: { name: string; onClose: (rows: SecretRow[] | null) => void }) {
  const [value, setValue] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const data = await postJson<Rows>(`${API}/${props.name}`, { value });
      props.onClose(data.items);
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal
      title={t.secretNames[props.name] ?? props.name}
      sticky
      onClose={() => props.onClose(null)}
    >
      <form className="form card-form" onSubmit={save}>
        <p className="form-hint">{t.secretHints[props.name]}</p>
        <PasswordField
          label={t.console.value}
          value={value}
          onChange={setValue}
          autoComplete="off"
        />
        <p className="form-hint">{t.console.keysHint}</p>
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy || !value.trim()}>
            {busy ? t.saving : t.console.save}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// Рабочее время компании, ожидание менеджера, текст передачи и цены агента.
function WorkHours(props: { policy: AgentPolicy; onSaved: (policy: AgentPolicy) => void }) {
  const policy = props.policy;
  const [from, setFrom] = useState(policy.work_from);
  const [to, setTo] = useState(policy.work_to);
  const [days, setDays] = useState(policy.work_days);
  const [wait, setWait] = useState(String(policy.wait_minutes));
  const [handoff, setHandoff] = useTypedText("agent.handoff", policy.handoff_text);
  const [prices, setPrices] = useState(policy.prices_on);
  const [kind, setKind] = useState(String(policy.price_type_id ?? ""));
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  function toggleDay(day: string) {
    setDays((value) => (value.includes(day) ? value.replace(day, "") : value + day));
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNote("");
    try {
      const body = {
        work_from: from,
        work_to: to,
        work_days: days,
        wait_minutes: Number(wait),
        handoff_text: handoff,
        prices_on: prices,
        price_type_id: kind ? Number(kind) : null,
      };
      props.onSaved(await postJson<AgentPolicy>("/api/v1/agent/hours", body));
      setHandoff(null);
      setError("");
      setNote(t.agent.saved);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="form agent-form" onSubmit={save}>
      <h3>{t.agent.hours}</h3>
      <p className="form-hint">{t.agent.hoursHint}</p>
      <div className="pair">
        <label className="field">
          {t.agent.workFrom}
          <select value={from} onChange={(event) => setFrom(event.target.value)}>
            {clockOptions(from).map((value) => (
              <option key={value}>{value}</option>
            ))}
          </select>
        </label>
        <label className="field">
          {t.agent.workTo}
          <select value={to} onChange={(event) => setTo(event.target.value)}>
            {clockOptions(to).map((value) => (
              <option key={value}>{value}</option>
            ))}
          </select>
        </label>
      </div>
      <fieldset className="checks">
        <legend>{t.agent.workDays}</legend>
        <div className="week">
          {t.chat.weekDays.map((name, index) => (
            <label key={name}>
              <input
                type="checkbox"
                checked={days.includes(String(index + 1))}
                onChange={() => toggleDay(String(index + 1))}
              />
              {name}
            </label>
          ))}
        </div>
      </fieldset>
      <label className="field">
        {t.agent.wait}
        <input
          type="number"
          min={0}
          max={60}
          required
          value={wait}
          onChange={(event) => setWait(event.target.value)}
        />
      </label>
      <p className="form-hint">{t.agent.waitHint}</p>
      <label className="field">
        {t.agent.handoffText}
        <LongText
          rows={2}
          limit={300}
          value={handoff}
          onChange={(event) => setHandoff(event.target.value)}
        />
      </label>
      <p className="form-hint">{t.agent.handoffHint}</p>
      <label className="toggle">
        <input
          type="checkbox"
          checked={prices}
          onChange={(event) => setPrices(event.target.checked)}
        />
        {t.agent.prices}
      </label>
      <p className="form-hint">{t.agent.pricesHint}</p>
      {prices && (
        <>
          <label className="field">
            {t.agent.priceType}
            <select value={kind} onChange={(event) => setKind(event.target.value)}>
              <option value="">{t.agent.priceTypeNone}</option>
              {/* Тип убрали из 1С: раньше список показывал «не выбран» (T62, круг 121). */}
              <KeptOption value={kind ? Number(kind) : null} among={policy.price_types ?? []} />
              {(policy.price_types ?? []).map((row) => (
                <option key={row.id} value={row.id}>
                  {row.name}
                </option>
              ))}
            </select>
            <ForeignTypes rows={policy.foreign_types} bare={policy.bare_types} />
          </label>
          <p className="form-hint">{t.agent.priceTypeHint}</p>
        </>
      )}
      {error && <ErrorLine text={error} />}
      <div className="actions">
        <button className="primary compact" type="submit" disabled={busy}>
          {busy ? t.saving : t.agent.save}
        </button>
        {note && <span className="muted">{note}</span>}
      </div>
    </form>
  );
}

// Настройка агента: черновик по кнопке, представление, модель и дневной лимит запросов.
function AgentBlock({ turn }: { turn: number }) {
  const [policy, setPolicy] = useState<AgentPolicy | null>(null);
  const [on, setOn] = useState(false);
  const [intro, setIntro] = useTypedText("agent.intro", policy?.intro ?? "");
  const [model, setModel] = useState("");
  const [effort, setEffort] = useState("");
  const [limit, setLimit] = useState("");
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  function fill(data: AgentPolicy) {
    setPolicy(data);
    setOn(data.drafts_on);
    setModel(data.model);
    setEffort(data.effort);
    setLimit(String(data.daily_limit));
  }

  useEffect(() => {
    let active = true;
    getJson<AgentPolicy>("/api/v1/agent/policy")
      .then((data) => active && fill(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn, again]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNote("");
    try {
      const body = { drafts_on: on, intro, model, effort, daily_limit: Number(limit) || 0 };
      fill(await postJson<AgentPolicy>("/api/v1/agent/policy", body));
      setIntro(null);
      setError("");
      setNote(t.agent.saved);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="console-block">
      <h2>{t.agent.block}</h2>
      <p className="muted">
        {t.agent.blockHint} <SectionLink section="agent" name={t.menuShort.agent} />
      </p>
      {!policy && <Reading error={error} onRetry={retry} />}
      {policy && (
        <form className="form agent-form" onSubmit={save}>
          {!policy.key_set && <p className="form-hint">{t.agent.noKey}</p>}
          <label className="toggle">
            <input type="checkbox" checked={on} onChange={(event) => setOn(event.target.checked)} />
            {t.agent.drafts}: {on ? t.agent.on : t.agent.off}
          </label>
          <TextField label={t.agent.intro} value={intro} onChange={setIntro} />
          <p className="form-hint">{t.agent.introHint}</p>
          <div className="pair">
            <ModelField id="policy-models" value={model} onChange={setModel} />
            <EffortField value={effort} onChange={setEffort} />
          </div>
          <p className="form-hint">
            {t.agent.modelHint} {t.agent.effortHint}
          </p>
          <div className="pair">
            <label className="field">
              {t.agent.limit}
              <input
                type="number"
                min={1}
                max={5000}
                required
                value={limit}
                onChange={(event) => setLimit(event.target.value)}
              />
            </label>
          </div>
          <p className="muted num">{t.agent.today(policy.calls_today, policy.daily_limit)}</p>
          {error && <ErrorLine text={error} />}
          <div className="actions">
            <button className="primary compact" type="submit" disabled={busy}>
              {busy ? t.saving : t.agent.save}
            </button>
            {note && <span className="muted">{note}</span>}
          </div>
        </form>
      )}
      {policy && <WorkHours policy={policy} onSaved={setPolicy} />}
    </section>
  );
}

// Способ расшифровки голосовых: своя служба или ElevenLabs. Способ решает, куда идёт звук клиента.
function VoiceBlock({ turn }: { turn: number }) {
  const [state, setState] = useState<VoiceState | null>(null);
  const [provider, setProvider] = useState("own");
  const [auto, setAuto] = useState(true);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  function fill(data: VoiceState) {
    setState(data);
    setProvider(data.provider);
    setAuto(data.auto);
  }

  useEffect(() => {
    let active = true;
    getJson<VoiceState>("/api/v1/console/voice")
      .then((data) => active && fill(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn, again]);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!state) return;
    // Звук клиентов пойдёт внешней службе: человек подтверждает это решение.
    const outward = provider === "elevenlabs" && state.provider !== "elevenlabs";
    if (outward && !(await askFirst(t.console.voiceAsk))) return;
    setBusy(true);
    setNote("");
    try {
      fill(await postJson<VoiceState>("/api/v1/console/voice", { provider, auto }));
      setError("");
      setNote(t.agent.saved);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const names: Record<string, string> = {
    own: t.console.voiceOwn,
    elevenlabs: t.console.voiceEleven,
  };
  return (
    <section className="console-block">
      <h2>{t.console.voice}</h2>
      <p className="muted">{t.console.voiceHint}</p>
      {!state && <Reading error={error} onRetry={retry} />}
      {state && (
        <form className="form agent-form" onSubmit={save}>
          <fieldset className="checks">
            <label>
              <input
                type="radio"
                name="voice-provider"
                checked={provider === "own"}
                onChange={() => setProvider("own")}
              />
              <span>
                {t.console.voiceOwn}
                <br />
                <small>{state.own_on ? t.console.voiceOwnHint : t.console.voiceOwnOff}</small>
              </span>
            </label>
            <label>
              <input
                type="radio"
                name="voice-provider"
                checked={provider === "elevenlabs"}
                onChange={() => setProvider("elevenlabs")}
              />
              <span>
                {t.console.voiceEleven}
                <br />
                <small>
                  {state.key_set ? t.console.voiceElevenHint : t.console.voiceElevenNoKey}{" "}
                  {!state.key_set && (
                    <SectionLink section="console" view="keys" name={t.console.keys} />
                  )}
                </small>
              </span>
            </label>
          </fieldset>
          <label className="toggle">
            <input
              type="checkbox"
              checked={auto}
              onChange={(event) => setAuto(event.target.checked)}
            />
            {t.console.voiceAuto}
          </label>
          <p className="muted">
            {state.active ? t.console.voiceActive(names[state.active]) : t.console.voiceOff}
          </p>
          {state.provider === "elevenlabs" && state.own_on && (
            <p className="form-hint">{t.console.voiceFallback}</p>
          )}
          {error && <ErrorLine text={error} />}
          <div className="actions">
            <button className="primary compact" type="submit" disabled={busy}>
              {busy ? t.saving : t.console.save}
            </button>
            {note && <span className="muted">{note}</span>}
          </div>
        </form>
      )}
    </section>
  );
}

// «Консоль платформы»: владелец платформы вводит ключи внешних служб и видит состояние каналов.
// Резервные копии (D-068): копии делает служба backup, карточка читает её состояние.
function BackupBlock() {
  const [state, setState] = useState<BackupState | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let active = true;
    getJson<BackupState>("/api/v1/console/backup")
      .then((data) => active && setState(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [again]);

  const problem = state ? backupProblem(state) : "";
  return (
    <section className="console-block">
      <h2>{t.console.backup}</h2>
      <p className="muted">{t.console.backupHint}</p>
      {(error || !state) && <Reading error={error} onRetry={retry} />}
      {state && (
        <ul className="keys">
          <li>
            <div>
              <b>{t.console.backupLast}</b>
              <small>{backupLine(state)}</small>
            </div>
            <span className={`badge ${backupBadge(state)}`}>{t.backupStates[state.state]}</span>
          </li>
          {state.disk && (
            <li>
              <div>
                <b>{t.console.disk}</b>
                <small>
                  {t.console.diskRoom(t.chat.size(state.disk.free), t.chat.size(state.disk.total))}
                </small>
              </div>
              <span className={`badge ${state.disk.low ? "state-failed" : "state-working"}`}>
                {state.disk.low ? t.console.diskLow : t.console.diskEnough}
              </span>
            </li>
          )}
        </ul>
      )}
      {problem && <ErrorLine text={problem} />}
      {state?.disk?.low && <ErrorLine text={t.roleDay.diskLow(t.chat.size(state.disk.free))} />}
    </section>
  );
}

// Попытки входа (T08): почты с неверными паролями и общий блок почты.
function LoginsBlock() {
  const [state, setState] = useState<LoginAlerts | null>(null);
  const [error, setError] = useState("");
  const [fault, setFault] = useState<Fault>(null);
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    getJson<LoginAlerts>("/api/v1/console/logins")
      .then((data) => active && setState(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [again]);

  async function unlock(email: string) {
    setBusy(true);
    setFault(null);
    try {
      setState(await postJson<LoginAlerts>("/api/v1/console/logins/unlock", { email }));
    } catch (problem) {
      setFault({ at: email, text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="console-block">
      <h2>{t.console.logins}</h2>
      {state && (
        <p className="muted">{t.console.loginsHint(state.limit, state.window, state.hours)}</p>
      )}
      {!state && <Reading error={error} onRetry={retry} />}
      {state && state.items.length === 0 && <p className="muted">{t.console.loginsNone}</p>}
      {state && state.items.length > 0 && (
        <ul className="keys">
          {state.items.map((row) => (
            <li key={row.email}>
              <div>
                <b>{row.email}</b>
                <small>
                  {t.console.loginLine(row.failures, row.addresses, formatStamp(row.last_at))}
                </small>
              </div>
              <span className={row.locked || row.held ? "badge bad" : "badge"}>
                {row.locked
                  ? t.console.loginLocked
                  : row.held
                    ? t.console.loginHeld
                    : t.console.loginOpen}
              </span>
              {(row.locked || row.held) && (
                <button
                  className="ghost compact"
                  type="button"
                  disabled={busy}
                  onClick={() => unlock(row.email)}
                >
                  {t.console.unlock}
                </button>
              )}
              <FaultLine fault={fault} at={row.email} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// Сбои CRM (T92, T100): что не открылось у сотрудников и где сервер ответил ошибкой. Строка прежней версии — уже могло
// быть исправлено обновлением.
function ScreensBlock() {
  const [state, setState] = useState<ScreenFaults | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let active = true;
    getJson<ScreenFaults>("/api/v1/console/faults")
      .then((data) => active && setState(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [again]);

  return (
    <section className="console-block">
      <h2>{t.console.screens}</h2>
      <p className="muted">{t.console.screensHint}</p>
      {!state && <Reading error={error} onRetry={retry} />}
      {state && state.items.length === 0 && <p className="muted">{t.console.screensNone}</p>}
      {state && state.items.length > 0 && (
        <ul className="keys">
          {state.items.map((row) => {
            const now = row.build === myBuild();
            return (
              <li key={`${row.place}|${row.cause}`}>
                <div>
                  <b>{faultPlace(row.place)}</b>
                  <small>
                    {t.console.screenTimes(row.times, formatStamp(row.last_at), row.last_by)}
                  </small>
                  <small>{t.fell.cause([row.place, row.cause].filter(Boolean).join(DOT))}</small>
                </div>
                {/* Сбой сервера версии экрана не знает. */}
                {row.build && (
                  <span className={now ? "badge bad" : "badge"}>
                    {now ? t.console.screenNow : t.console.screenOld}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function JobsBlock() {
  const [state, setState] = useState<JobsState | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let active = true;
    const load = () =>
      getJson<JobsState>("/api/v1/console/jobs")
        .then((data) => {
          if (!active) return;
          setState(data);
          setError("");
        })
        .catch((problem) => active && setError(problemText(problem)));
    void load();
    const timer = window.setInterval(() => void load(), 15000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [again]);

  return (
    <section className="console-block">
      <h2>{t.console.jobs}</h2>
      <p className="muted">{t.console.jobsHint}</p>
      {(error || !state) && <Reading error={error} onRetry={retry} />}
      {state && (
        <>
          <ul className="keys">
            <li>
              <div>
                <b>{t.console.worker}</b>
                <small>
                  {`${t.console.jobsQueued}: ${state.queued}\u00a0· ${t.console.jobsRunning}: ${state.running}\u00a0· ${t.console.jobsFailed}: ${state.failed_day}`}
                </small>
              </div>
              <span className={`badge ${state.worker_alive ? "state-on" : "state-failed"}`}>
                {state.worker_alive
                  ? t.console.workerOn
                  : t.console.workerOff(formatMoment(state.worker_seen_at))}
              </span>
            </li>
          </ul>
          {state.last_failed.length > 0 && (
            <>
              <p className="muted">{t.console.jobsLastFailed}</p>
              <ul className="keys">
                {state.last_failed.map((row, index) => (
                  <li key={`${row.finished_at}-${index}`}>
                    <div>
                      <b>{t.jobKinds[row.kind] ?? row.kind}</b>
                      <small>{t.errors[row.error] ?? row.error}</small>
                    </div>
                    <span className="muted">{formatMoment(row.finished_at)}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
          {/* ПК с CRM спал 8 часов, и об этом не узнал никто (T102). */}
          {!!state.stood?.length && (
            <>
              <p className="muted">{t.console.stood}</p>
              <ul className="keys">
                {state.stood.map((row) => (
                  <li key={row.since}>
                    <div>
                      {t.console.stoodRow(formatMoment(row.since), formatMoment(row.until))}
                    </div>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </section>
  );
}

// Порядок консоли (S62): разделы консоли — представления в колонке слева, как Setup в Salesforce.
const VIEWS = ["health", "onec", "keys", "agent", "numbers", "summary"];

export default function Console() {
  const [view, setView] = useStartView("health");
  useViews(
    VIEWS.map((key) => ({ key, label: t.console.views[key] })),
    view,
    setView,
  );
  const [rows, setRows] = useState<SecretRow[] | null>(null);
  const [channels, setChannels] = useState<ChatChannels | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  // Ключ задан или удалён: блок агента читает настройку заново.
  const [keysTurn, setKeysTurn] = useState(0);
  const [fault, setFault] = useState<Fault>(null);
  // Ошибка чтения стоит в своём представлении: чужая красная строка сбивает с толку (T62).
  const [unread, setUnread] = useState<{ keys?: string; numbers?: string }>({});
  const [turn, setTurn] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    const failed = (part: "keys" | "numbers") => (problem: unknown) =>
      active && setUnread((now) => ({ ...now, [part]: problemText(problem) }));
    getJson<Rows>(API)
      .then((data) => active && setRows(data.items))
      .catch(failed("keys"));
    getJson<ChatChannels>("/api/v1/chat/channels")
      .then((data) => active && setChannels(data))
      .catch(failed("numbers"));
    return () => {
      active = false;
    };
  }, [turn]);

  const again = () => {
    setUnread({});
    setTurn((value) => value + 1);
  };

  async function clear(name: string) {
    if (!(await askFirst(t.console.clearAsk))) return;
    setBusy(true);
    setFault(null);
    try {
      setRows((await postJson<Rows>(`${API}/${name}/clear`)).items);
      setKeysTurn((value) => value + 1);
    } catch (problem) {
      setFault({ at: name, text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  function state(row: SecretRow) {
    if (!row.is_set) return <span className="badge">{t.console.notSet}</span>;
    if (!row.readable) return <span className="badge state-failed">{t.console.broken}</span>;
    return (
      <span className="badge state-on num">
        {t.console.isSet(formatMoment(row.updated_at), row.updated_by)}
      </span>
    );
  }

  return (
    <>
      <SectionHead />
      {/* 1 блок в представлении: заголовок блока повторил бы заголовок страницы. */}
      <div
        className="console-view"
        data-blocks={["keys", "numbers", "summary"].includes(view) ? 1 : 2}
      >
        {view === "health" && (
          <>
            <JobsBlock />
            <BackupBlock />
            <LoginsBlock />
            <ScreensBlock />
          </>
        )}
        {view === "onec" && <OnecPart />}
        {view === "keys" && (
          <section className="console-block">
            <h2>{t.console.keys}</h2>
            <p className="muted">{t.console.keysHint}</p>
            {unread.keys && <ErrorLine text={unread.keys} onRetry={again} />}
            {!rows && !unread.keys && <p className="muted loading">{t.loading}</p>}
            <ul className="keys">
              {(rows ?? []).map((row) => (
                <li key={row.name}>
                  <div>
                    <b>{t.secretNames[row.name] ?? row.name}</b>
                    <small>{t.secretHints[row.name]}</small>
                  </div>
                  {state(row)}
                  <span className="actions">
                    <button
                      className="ghost compact"
                      type="button"
                      onClick={() => setEditing(row.name)}
                    >
                      {row.is_set ? t.console.replace : t.console.set}
                    </button>
                    {row.is_set && (
                      <button
                        className="ghost compact"
                        type="button"
                        disabled={busy}
                        onClick={() => void clear(row.name)}
                      >
                        {t.console.clear}
                      </button>
                    )}
                  </span>
                  <FaultLine fault={fault} at={row.name} />
                </li>
              ))}
            </ul>
          </section>
        )}
        {view === "agent" && (
          <>
            <AgentBlock turn={keysTurn} />
            <VoiceBlock turn={keysTurn} />
          </>
        )}
        {view === "summary" && <SummaryBlock turn={keysTurn} />}
        {view === "numbers" && (
          <section className="console-block">
            <h2>{t.console.channels}</h2>
            <p className="muted">
              {t.console.channelsHint}{" "}
              <SectionLink section="chat" view="numbers" name={t.chat.numbers} />
            </p>
            {unread.numbers && <ErrorLine text={unread.numbers} onRetry={again} />}
            {!channels && !unread.numbers && <p className="muted loading">{t.loading}</p>}
            {channels && channels.items.length === 0 && (
              <p className="muted">{t.console.noChannels}</p>
            )}
            <ul className="keys">
              {(channels?.items ?? []).map((channel) => (
                <li key={channel.id}>
                  <div>
                    <b>{channel.title}</b>
                    <small>
                      {[t.chatKinds[channel.kind], t.chatModes[channel.mode]]
                        .filter(Boolean)
                        .join(DOT)}
                    </small>
                  </div>
                  <span className={`badge state-${channel.state}`}>
                    {t.chatStates[channel.state] ?? channel.state}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
      {editing !== null && (
        <KeyForm
          name={editing}
          onClose={(saved) => {
            setEditing(null);
            if (saved) {
              setRows(saved);
              setKeysTurn((value) => value + 1);
            }
          }}
        />
      )}
    </>
  );
}
