import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Check, Pencil, Plus, RefreshCw, X } from "lucide-react";
import { getJson, postJson } from "../api";
import { DOT, formatCount, formatDate, formatMoment } from "../format";
import { problemText, useReveal } from "../hooks";
import { t } from "../strings";
import type { ClientProfile, ProfileFact } from "../types";
import { ErrorLine, FaultLine, Reading } from "../ui";
import type { Fault } from "../ui";
import { UndoRow } from "../UndoBar";

const f = t.clientProfile;
// Пока ИИ собирает профиль, карточка читает его заново раз в 5 секунд.
const PROFILE_POLL_MS = 5000;

function sourceLine(fact: ProfileFact): string {
  if (fact.sources.length === 0) return fact.by ? f.byManager(fact.by) : "";
  const seen = new Set<string>();
  const parts: string[] = [];
  for (const source of fact.sources) {
    const line = f.fromChat(formatDate(source.at), source.channel);
    if (!seen.has(line)) parts.push(line);
    seen.add(line);
  }
  const who = fact.state === "confirmed" && fact.by ? f.editedBy(fact.by) : "";
  return [...parts, who].filter(Boolean).join(DOT);
}

function FactRow(props: { fact: ProfileFact; canEdit: boolean; onChange: () => void }) {
  const { fact } = props;
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(fact.value);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Убранный факт стоит на месте с «Вернуть», пока карточка открыта (D-237).
  const [removed, setRemoved] = useState(false);

  async function save(body: { value?: string; state?: string }) {
    setBusy(true);
    try {
      await postJson<ProfileFact>(`/api/v1/agent/facts/${fact.id}`, body);
      setEditing(false);
      setError("");
      setRemoved(body.state === "removed");
      if (body.state !== "removed") props.onChange();
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void save({ value });
  }

  if (removed) {
    return (
      <li className="profile-fact">
        <UndoRow
          text={t.undo.fact(fact.value)}
          busy={busy}
          onBack={() => void save({ state: fact.state })}
        />
        {error && <ErrorLine text={error} />}
      </li>
    );
  }
  return (
    <li className={fact.state === "new" ? "profile-fact proposed" : "profile-fact"}>
      <span className="profile-field">{t.profileFields[fact.field] ?? fact.field}</span>
      {editing ? (
        <form className="profile-edit" onSubmit={submit}>
          <input
            type="text"
            aria-label={f.value}
            maxLength={300}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            required
          />
          <div className="actions">
            <button
              className="ghost compact"
              type="button"
              disabled={busy}
              onClick={() => setEditing(false)}
            >
              {f.cancel}
            </button>
            <button className="primary compact" type="submit" disabled={busy}>
              {f.save}
            </button>
          </div>
        </form>
      ) : (
        <span className="profile-value">
          {fact.value}
          {fact.state === "new" && <span className="badge">{t.factStates.new}</span>}
        </span>
      )}
      <small className="muted">{sourceLine(fact)}</small>
      {props.canEdit && !editing && (
        <span className="profile-actions">
          {fact.state === "new" && (
            <button
              className="icon-button"
              type="button"
              title={f.confirm}
              aria-label={f.confirm}
              disabled={busy}
              onClick={() => void save({ state: "confirmed" })}
            >
              <Check aria-hidden="true" />
            </button>
          )}
          <button
            className="icon-button"
            type="button"
            title={f.edit}
            aria-label={f.edit}
            disabled={busy}
            onClick={() => {
              setValue(fact.value);
              setEditing(true);
            }}
          >
            <Pencil aria-hidden="true" />
          </button>
          <button
            className="icon-button"
            type="button"
            title={f.remove}
            aria-label={f.remove}
            disabled={busy}
            onClick={() => void save({ state: "removed" })}
          >
            <X aria-hidden="true" />
          </button>
        </span>
      )}
      {error && <ErrorLine text={error} />}
    </li>
  );
}

// Профиль клиента в карточке (D-064): факты из переписки с источником и решение менеджера.
export default function ProfilePart({ clientId, canEdit }: { clientId: number; canEdit: boolean }) {
  const [data, setData] = useState<ClientProfile | null>(null);
  const [fault, setFault] = useState<Fault>(null);
  const [turn, setTurn] = useState(0);
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [field, setField] = useState("needs");
  const [value, setValue] = useState("");
  // «Повторить» — только для чтения: ошибка кнопки живёт отдельно и таймером не стирается.
  const [lost, setLost] = useState("");
  const refresh = useCallback(() => setTurn((count) => count + 1), []);
  const form = useReveal<HTMLFormElement>(adding);

  useEffect(() => {
    let active = true;
    getJson<ClientProfile>(`/api/v1/agent/clients/${clientId}/profile`)
      .then((next) => {
        if (!active) return;
        setData(next);
        setLost("");
      })
      .catch((problem) => active && setLost(problemText(problem)));
    return () => {
      active = false;
    };
  }, [clientId, turn]);

  const waiting = data?.state === "wait";
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(refresh, PROFILE_POLL_MS);
    return () => window.clearInterval(timer);
  }, [waiting, refresh]);

  async function act(at: string, run: () => Promise<unknown>) {
    setBusy(true);
    try {
      await run();
      setFault(null);
      refresh();
    } catch (problem) {
      setFault({ at, text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  function add(event: FormEvent) {
    event.preventDefault();
    void act("add", async () => {
      await postJson(`/api/v1/agent/clients/${clientId}/profile/facts`, { field, value });
      setAdding(false);
      setValue("");
    });
  }

  const order = Object.keys(t.profileFields);
  const facts = [...(data?.facts ?? [])].sort(
    (a, b) => order.indexOf(a.field) - order.indexOf(b.field) || a.id - b.id,
  );
  const stateLine = data?.state ? t.profileStates[data.state] : "";
  return (
    <section className="card-part profile-part">
      <h3>{f.title}</h3>
      <p className="muted">{canEdit ? f.hint : f.hintRead}</p>
      {(lost || !data) && <Reading error={lost} onRetry={refresh} />}
      {data && !data.state && facts.length === 0 && <p className="muted">{f.empty}</p>}
      {stateLine && <p className="muted">{stateLine}</p>}
      {data?.state === "ready" && data.built_at && (
        <p className="muted num">
          {f.built(formatMoment(data.built_at), formatCount(data.messages))}
        </p>
      )}
      {facts.length > 0 && (
        <ul className="profile-facts">
          {facts.map((fact) => (
            <FactRow key={fact.id} fact={fact} canEdit={canEdit} onChange={refresh} />
          ))}
        </ul>
      )}
      {canEdit && adding && (
        <form className="profile-edit" onSubmit={add} ref={form}>
          <select
            aria-label={f.field}
            value={field}
            onChange={(event) => setField(event.target.value)}
          >
            {Object.entries(t.profileFields).map(([key, title]) => (
              <option key={key} value={key}>
                {title}
              </option>
            ))}
          </select>
          <input
            type="text"
            aria-label={f.value}
            maxLength={300}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            required
          />
          <FaultLine fault={fault} at="add" />
          <div className="actions">
            <button className="ghost compact" type="button" onClick={() => setAdding(false)}>
              {f.cancel}
            </button>
            <button className="primary compact" type="submit" disabled={busy}>
              {f.save}
            </button>
          </div>
        </form>
      )}
      {canEdit && data && (
        <div className="profile-buttons">
          {!adding && (
            <button className="link with-icon" type="button" onClick={() => setAdding(true)}>
              <Plus aria-hidden="true" />
              {f.add}
            </button>
          )}
          <button
            className="link with-icon"
            type="button"
            disabled={busy || waiting}
            onClick={() =>
              void act("build", () => postJson(`/api/v1/agent/clients/${clientId}/profile`))
            }
          >
            <RefreshCw aria-hidden="true" />
            {f.build}
          </button>
          <FaultLine fault={fault} at="build" />
        </div>
      )}
    </section>
  );
}
