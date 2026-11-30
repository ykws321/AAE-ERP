import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { getJson, postJson } from "../api";
import { formatMoment } from "../format";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { AgentPolicy, ChatChannels, JobsState, SecretRow } from "../types";
import { ErrorLine, Modal, PasswordField, TextField } from "../ui";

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

// Настройка агента: черновики, представление, модель и дневной лимит.
function AgentBlock({ turn }: { turn: number }) {
  const [policy, setPolicy] = useState<AgentPolicy | null>(null);
  const [on, setOn] = useState(false);
  const [intro, setIntro] = useState("");
  const [model, setModel] = useState("");
  const [limit, setLimit] = useState("");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  function fill(data: AgentPolicy) {
    setPolicy(data);
    setOn(data.drafts_on);
    setIntro(data.intro);
    setModel(data.model);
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
  }, [turn]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNote("");
    try {
      const body = { drafts_on: on, intro, model, daily_limit: Number(limit) || 0 };
      fill(await postJson<AgentPolicy>("/api/v1/agent/policy", body));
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
      <p className="muted">{t.agent.blockHint}</p>
      {!policy && !error && <p className="muted">{t.loading}</p>}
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
            <TextField label={t.agent.model} value={model} onChange={setModel} />
            <label className="field">
              {t.agent.limit}
              <input
                type="number"
                min={1}
                max={5000}
                value={limit}
                onChange={(event) => setLimit(event.target.value)}
              />
            </label>
          </div>
          <p className="muted num">{t.agent.today(policy.drafts_today, policy.daily_limit)}</p>
          {error && <ErrorLine text={error} />}
          <div className="actions">
            <button className="primary compact" type="submit" disabled={busy}>
              {busy ? t.saving : t.agent.save}
            </button>
            {note && <span className="muted">{note}</span>}
          </div>
        </form>
      )}
      {!policy && error && <ErrorLine text={error} />}
    </section>
  );
}

// «Консоль платформы»: владелец платформы вводит ключи внешних служб и видит состояние каналов.
function JobsBlock() {
  const [state, setState] = useState<JobsState | null>(null);
  const [error, setError] = useState("");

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
  }, []);

  return (
    <section className="console-block">
      <h2>{t.console.jobs}</h2>
      <p className="muted">{t.console.jobsHint}</p>
      {error && <ErrorLine text={error} />}
      {state && (
        <>
          <ul className="keys">
            <li>
              <div>
                <b>{t.console.worker}</b>
                <small>
                  {`${t.console.jobsQueued}: ${state.queued} · ${t.console.jobsRunning}: ${state.running} · ${t.console.jobsFailed}: ${state.failed_day}`}
                </small>
              </div>
              <span className={`badge ${state.worker_alive ? "state-working" : "state-failed"}`}>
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
        </>
      )}
    </section>
  );
}

export default function Console() {
  const [rows, setRows] = useState<SecretRow[] | null>(null);
  const [channels, setChannels] = useState<ChatChannels | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  // Ключ задан или удалён: блок агента читает настройку заново.
  const [keysTurn, setKeysTurn] = useState(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    getJson<Rows>(API)
      .then((data) => active && setRows(data.items))
      .catch((problem) => active && setError(problemText(problem)));
    getJson<ChatChannels>("/api/v1/chat/channels")
      .then((data) => active && setChannels(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, []);

  async function clear(name: string) {
    if (!window.confirm(t.console.clearAsk)) return;
    setBusy(true);
    try {
      setRows((await postJson<Rows>(`${API}/${name}/clear`)).items);
      setKeysTurn((value) => value + 1);
      setError("");
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  function state(row: SecretRow) {
    if (!row.is_set) return <span className="badge">{t.console.notSet}</span>;
    if (!row.readable) return <span className="badge state-failed">{t.console.broken}</span>;
    return (
      <span className="badge state-working num">
        {t.console.isSet(formatMoment(row.updated_at), row.updated_by)}
      </span>
    );
  }

  return (
    <>
      <div className="section-head">
        <h1>{t.menu.console}</h1>
      </div>
      {error && <ErrorLine text={error} />}
      <section className="console-block">
        <h2>{t.console.keys}</h2>
        <p className="muted">{t.console.keysHint}</p>
        {!rows && !error && <p className="muted">{t.loading}</p>}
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
            </li>
          ))}
        </ul>
      </section>
      <AgentBlock turn={keysTurn} />
      <JobsBlock />
      <section className="console-block">
        <h2>{t.console.channels}</h2>
        <p className="muted">{t.console.channelsHint}</p>
        {channels && channels.items.length === 0 && <p className="muted">{t.console.noChannels}</p>}
        <ul className="keys">
          {(channels?.items ?? []).map((channel) => (
            <li key={channel.id}>
              <div>
                <b>{channel.title}</b>
                <small>
                  {[t.chatKinds[channel.kind], t.chatModes[channel.mode]]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </div>
              <span className={`badge state-${channel.state}`}>
                {t.chatStates[channel.state] ?? channel.state}
              </span>
            </li>
          ))}
        </ul>
      </section>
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
