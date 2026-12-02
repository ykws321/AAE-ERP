import { useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { TelegramOwn, TelegramState } from "../types";
import { ErrorLine, NoteLine } from "../ui";
import type { Note } from "../ui";

const g = t.telegram;

// Консоль: утренняя сводка в Telegram. Компания Telegram не использует: выключено (D-098).
export function TelegramBlock({ turn }: { turn: number }) {
  const [state, setState] = useState<TelegramState | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    getJson<TelegramState>("/api/v1/telegram/state")
      .then((data) => active && setState(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn]);

  async function flip() {
    if (!state) return;
    setBusy(true);
    try {
      setState(await postJson<TelegramState>("/api/v1/telegram/state", { on: !state.on }));
      setError("");
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="console-block">
      <h2>{g.block}</h2>
      <p className="muted">{g.blockHint}</p>
      {error && <ErrorLine text={error} />}
      {state && (
        <ul className="keys">
          <li>
            <div>
              <b>{g.morning}</b>
              <small>{state.token_set ? g.tokenSet(state.bot_name) : g.noToken}</small>
            </div>
            <span className={`badge ${state.on ? "state-working" : ""}`}>
              {state.on ? g.on : g.off}
            </span>
            <button
              className="ghost compact"
              type="button"
              disabled={busy || (!state.on && !state.token_set)}
              onClick={flip}
            >
              {state.on ? g.turnOff : g.turnOn}
            </button>
          </li>
        </ul>
      )}
    </section>
  );
}

// Профиль: свой чат Telegram. Блок виден, только если сводка компании включена.
export function TelegramPart() {
  const [own, setOwn] = useState<TelegramOwn | null>(null);
  const [link, setLink] = useState("");
  const [note, setNote] = useState<Note>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    getJson<TelegramOwn>("/api/v1/account/telegram")
      .then((data) => active && setOwn(data))
      .catch(() => active && setOwn(null));
    return () => {
      active = false;
    };
  }, []);

  async function run(path: string, body: object = {}) {
    setBusy(true);
    setNote(null);
    try {
      if (path.endsWith("/link")) {
        setLink((await postJson<{ url: string }>(path, body)).url);
      } else {
        setOwn(await postJson<TelegramOwn>(path, body));
        setLink("");
      }
    } catch (problem) {
      setNote({ ok: false, text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  if (!own || !own.on || !own.allowed) return null;
  const api = "/api/v1/account/telegram";
  return (
    <section className="form">
      <h3>{g.title}</h3>
      <p className="form-hint">{own.linked ? g.linked : g.notLinked}</p>
      {link && (
        <p className="form-hint">
          <a href={link} target="_blank" rel="noreferrer">
            {g.open}
          </a>{" "}
          {g.linkHint}
        </p>
      )}
      {own.linked && (
        <label className="check">
          <input
            type="checkbox"
            checked={own.morning}
            disabled={busy}
            onChange={(event) => void run(`${api}/morning`, { on: event.target.checked })}
          />
          {g.morningOwn}
        </label>
      )}
      <NoteLine note={note} />
      <button
        className="ghost compact"
        type="button"
        disabled={busy}
        onClick={() => void run(own.linked ? `${api}/unlink` : `${api}/link`)}
      >
        {own.linked ? g.unlink : g.link}
      </button>
    </section>
  );
}
