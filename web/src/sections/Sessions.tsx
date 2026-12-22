import { useCallback, useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { formatMoment } from "../format";
import { problemText } from "../hooks";
import { t } from "../strings";
import { ErrorLine } from "../ui";

const s = t.sessions;

type LoginSession = {
  id: number;
  device: string;
  ip: string | null;
  created_at: string;
  active_at: string;
  current: boolean;
  locked: boolean;
};

// Открытые входы (S95). Без userId — свои, с ним — входы сотрудника: их ведёт владелец платформы.
export function Sessions({ userId }: { userId?: number }) {
  const path = userId ? `/api/v1/users/${userId}/logins` : "/api/v1/account/logins";
  const [rows, setRows] = useState<LoginSession[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    getJson<LoginSession[]>(path)
      .then((items) => {
        setRows(items);
        setError("");
      })
      .catch((problem: unknown) => setError(problemText(problem)));
  }, [path]);
  useEffect(load, [load]);

  // Без id закрываются все входы, кроме текущего.
  async function close(id?: number) {
    setBusy(true);
    setError("");
    try {
      setRows(await postJson<LoginSession[]>(`${path}/close`, id ? { id } : {}));
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const others = (rows ?? []).filter((row) => !row.current);
  return (
    <section className="form">
      <h3>{userId ? s.titleOf : s.title}</h3>
      <p className="form-hint">{userId ? s.hintOf : s.hint}</p>
      {!rows && !error && <p className="muted">{t.loading}</p>}
      {rows && rows.length === 0 && <p className="muted">{s.none}</p>}
      {rows && rows.length > 0 && (
        <ul className="login-list">
          {rows.map((row) => (
            <li key={row.id}>
              <div>
                <b>{row.device || s.unknown}</b>
                {row.current && <span className="badge">{s.current}</span>}
                {row.locked && <span className="badge">{s.locked}</span>}
                <small className="num">
                  {[s.line(formatMoment(row.created_at), formatMoment(row.active_at)), row.ip]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </div>
              {!row.current && (
                <button
                  className="ghost compact"
                  type="button"
                  disabled={busy}
                  aria-label={s.closeLabel(row.device || s.unknown)}
                  onClick={() => void close(row.id)}
                >
                  {s.close}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {others.length > 1 && (
        <button
          className="ghost compact"
          type="button"
          disabled={busy}
          onClick={() => void close()}
        >
          {userId ? s.closeAll : s.closeOthers}
        </button>
      )}
      {error && <ErrorLine text={error} onRetry={load} />}
    </section>
  );
}
