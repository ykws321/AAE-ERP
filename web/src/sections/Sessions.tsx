import { useCallback, useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { DOT, formatMoment } from "../format";
import { problemText } from "../hooks";
import { t } from "../strings";
import { FaultLine, Reading } from "../ui";
import type { Fault } from "../ui";

const s = t.sessions;
// Столько входов видно сразу: код и новый пароль сотрудника стоят ниже списка (T62).
const SHOWN = 5;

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
  const [fault, setFault] = useState<Fault>(null);
  const [lost, setLost] = useState("");
  const [busy, setBusy] = useState(false);
  const [all, setAll] = useState(false);

  const load = useCallback(() => {
    getJson<LoginSession[]>(path)
      .then((items) => {
        setRows(items);
        setLost("");
      })
      .catch((problem: unknown) => setLost(problemText(problem)));
  }, [path]);
  useEffect(load, [load]);

  // Без id закрываются все входы, кроме текущего.
  async function close(id?: number) {
    setBusy(true);
    setFault(null);
    try {
      setRows(await postJson<LoginSession[]>(`${path}/close`, id ? { id } : {}));
    } catch (problem) {
      setFault({ at: id ? String(id) : "all", text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  const others = (rows ?? []).filter((row) => !row.current);
  const hidden = all ? 0 : Math.max(0, (rows?.length ?? 0) - SHOWN);
  return (
    <section className="form">
      <h3>{userId ? s.titleOf : s.title}</h3>
      <p className="form-hint">{userId ? s.hintOf : s.hint}</p>
      {!rows && <Reading error={lost} onRetry={load} />}
      {rows && rows.length === 0 && <p className="muted">{s.none}</p>}
      {rows && rows.length > 0 && (
        <ul className="login-list">
          {rows.slice(0, rows.length - hidden).map((row) => (
            <li key={row.id}>
              <div>
                <b>{row.device || s.unknown}</b>
                {row.current && <span className="badge">{s.current}</span>}
                {row.locked && <span className="badge">{s.locked}</span>}
                <small className="num">
                  {[s.line(formatMoment(row.created_at), formatMoment(row.active_at)), row.ip]
                    .filter(Boolean)
                    .join(DOT)}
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
              <FaultLine fault={fault} at={String(row.id)} />
            </li>
          ))}
        </ul>
      )}
      {hidden > 0 && (
        <button className="ghost compact" type="button" onClick={() => setAll(true)}>
          {s.more(hidden)}
        </button>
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
      <FaultLine fault={fault} at="all" />
    </section>
  );
}
