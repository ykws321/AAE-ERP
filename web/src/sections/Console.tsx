import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { getJson, postJson } from "../api";
import { formatMoment } from "../format";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { ChatChannels, SecretRow } from "../types";
import { ErrorLine, Modal, PasswordField } from "../ui";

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

// «Консоль платформы»: владелец платформы вводит ключи внешних служб и видит состояние каналов.
export default function Console() {
  const [rows, setRows] = useState<SecretRow[] | null>(null);
  const [channels, setChannels] = useState<ChatChannels | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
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
            if (saved) setRows(saved);
          }}
        />
      )}
    </>
  );
}
