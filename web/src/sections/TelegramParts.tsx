import { useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { TelegramOwn } from "../types";
import { NoteLine } from "../ui";
import type { Note } from "../ui";

const g = t.telegram;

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
