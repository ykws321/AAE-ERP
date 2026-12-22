import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Eye } from "lucide-react";
import { ApiError, endView, getJson, postJson, viewChanged } from "../api";
import type { Me } from "../api";
import { formatMoment } from "../format";
import { problemText } from "../hooks";
import { t } from "../strings";
import { ErrorLine } from "../ui";
import { CodeField } from "./SecondFactor";

const s = t.viewAs;

// Полоса поверх экрана сотрудника (S96): чей это экран, только чтение, как закончить.
export function ViewBand({ me }: { me: Me }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function finish() {
    setBusy(true);
    try {
      await endView();
      viewChanged();
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  const name = `${me.first_name} ${me.last_name}`.trim() || me.email;
  return (
    <div className="top-band" role="status">
      <Eye aria-hidden="true" />
      <p>
        <b>{s.band(name)}</b>
        <small>{error || s.bandHint(t.roles[me.role] ?? me.role)}</small>
      </p>
      <button className="ghost compact" type="button" disabled={busy} onClick={() => void finish()}>
        {s.finish}
      </button>
    </div>
  );
}

// Начало просмотра в окне сотрудника. Код вводит тот, кто смотрит.
export function ViewStart({ userId }: { userId: number }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function begin(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await postJson(`/api/v1/users/${userId}/view`, { code });
      viewChanged();
    } catch (problem) {
      setError(
        problem instanceof ApiError && problem.code === "section_not_yours"
          ? t.errors.view_not_allowed
          : problemText(problem),
      );
      setCode("");
      setBusy(false);
    }
  }

  return (
    <form className="form" onSubmit={begin}>
      <h3>{s.title}</h3>
      <p className="form-hint">{s.hint}</p>
      <CodeField value={code} onChange={setCode} />
      {error && <ErrorLine text={error} />}
      <div className="actions">
        <button className="ghost" type="submit" disabled={busy}>
          {s.start}
        </button>
      </div>
    </form>
  );
}

type View = { viewer: string; started_at: string; ended_at: string | null };

// Профиль: кто смотрел мой экран.
export function ViewsPart() {
  const [rows, setRows] = useState<View[] | null>(null);
  const [error, setError] = useState("");
  const [turn, setTurn] = useState(0);

  useEffect(() => {
    let active = true;
    getJson<View[]>("/api/v1/account/views")
      .then((items) => {
        if (!active) return;
        setRows(items);
        setError("");
      })
      .catch((problem: unknown) => {
        if (active) setError(problemText(problem));
      });
    return () => {
      active = false;
    };
  }, [turn]);

  return (
    <section className="form">
      <h3>{s.seenTitle}</h3>
      <p className="form-hint">{s.seenHint}</p>
      {!rows && !error && <p className="muted loading">{t.loading}</p>}
      {rows && rows.length === 0 && <p className="muted">{s.seenNone}</p>}
      {rows && rows.length > 0 && (
        <ul className="login-list">
          {rows.map((row) => (
            <li key={row.started_at}>
              <div>
                <b>{row.viewer}</b>
                {!row.ended_at && <span className="badge">{s.now}</span>}
                <small className="num">
                  {s.line(formatMoment(row.started_at), row.ended_at && formatMoment(row.ended_at))}
                </small>
              </div>
            </li>
          ))}
        </ul>
      )}
      {error && <ErrorLine text={error} onRetry={() => setTurn(turn + 1)} />}
    </section>
  );
}
