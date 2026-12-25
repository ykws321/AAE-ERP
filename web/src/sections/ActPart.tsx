import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { FileText } from "lucide-react";
import { getJson, postJson } from "../api";
import { actPeriod, actStatus, actWaiting, defaultPeriod } from "../acts";
import { today } from "../format";
import { actsMoved, problemText, useAgain, useOnScreen } from "../hooks";
import { fileLook } from "../links";
import { t } from "../strings";
import { windowSaved } from "../typed";
import type { ClientAct } from "../types";
import { ErrorLine, OnecLate, Reading } from "../ui";

const a = t.clients.acts;
// Акт в работе: экран спрашивает сервер раз в 20 секунд, коннектор ходит раз в 5 минут.
const EVERY_MS = 20000;
// Предел сервера: onec.acts_of.
const ACTS_SHOWN = 5;

// Акт сверки в карточке клиента (A-031): период, запрос в 1С, готовые файлы.
export default function ActPart(props: { clientId: number }) {
  const url = `/api/v1/clients/${props.clientId}/acts`;
  const state = `/api/v1/clients/${props.clientId}/act-state`;
  const [acts, setActs] = useState<ClientAct[] | null>(null);
  // Покупателя 1С у карточки нет — форма отказывала бы после нажатия (T62, круг 76).
  const [inOnec, setInOnec] = useState(true);
  const [period, setPeriod] = useState(() => defaultPeriod(today()));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Чтение идёт по таймеру: своя ошибка уходит с первым ответом, ошибка кнопки остаётся.
  const [lost, setLost] = useState("");
  const [again, retry] = useAgain(setLost);

  useEffect(() => {
    let active = true;
    const load = () =>
      getJson<{ in_onec: boolean; items: ClientAct[] }>(state)
        .then((data) => {
          if (!active) return;
          setActs(data.items);
          setInOnec(data.in_onec);
          setLost("");
        })
        .catch((problem) => active && setLost(problemText(problem)));
    void load();
    const timer = window.setInterval(() => {
      if (!document.hidden) void load();
    }, EVERY_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [state, again]);

  async function ask(event: FormEvent) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true);
    setError("");
    try {
      const act = await postJson<ClientAct>(url, period);
      setActs((rows) => [act, ...(rows ?? []).filter((row) => row.id !== act.id)]);
      windowSaved(form);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  // Человек увидел ответ 1С: строка «Акты сверки» уходит с «Моего дня» (T62). Отказ — не беда:
  // строка останется до следующего раза.
  const fresh = Boolean(acts?.some((act) => act.fresh));
  const list = useOnScreen<HTMLUListElement>(fresh, () => {
    postJson(`${url}/seen`).then(actsMoved, () => undefined);
  });

  const waiting = acts !== null && actWaiting(acts);
  return (
    <section className="card-part act-part">
      <h3>{a.title}</h3>
      {!inOnec && <p className="muted">{a.notInOnec}</p>}
      {inOnec && (
        <form className="act-form" onSubmit={ask}>
          <label className="day-field">
            <span>{a.start}</span>
            <input
              type="date"
              required
              value={period.start}
              max={period.end}
              onChange={(event) => setPeriod({ ...period, start: event.target.value })}
            />
          </label>
          <label className="day-field">
            <span>{a.end}</span>
            <input
              type="date"
              required
              value={period.end}
              min={period.start}
              max={today()}
              onChange={(event) => setPeriod({ ...period, end: event.target.value })}
            />
          </label>
          <button type="submit" className="ghost with-icon" disabled={busy || waiting}>
            <FileText aria-hidden="true" />
            {a.ask}
          </button>
        </form>
      )}
      {inOnec && <OnecLate what="act" otherwise={<p className="muted">{a.hint}</p>} />}
      {error && <ErrorLine text={error} />}
      {(lost || !acts) && <Reading error={lost} onRetry={retry} />}
      {inOnec && acts && acts.length === 0 && <p className="muted">{a.empty}</p>}
      {acts && acts.length > 0 && (
        <ul className="act-list" ref={list}>
          {acts.map((act) => (
            <li key={act.id}>
              <span className="num">{actPeriod(act)}</span>
              <span className={act.status === "failed" ? "act-failed" : "muted"}>
                {actStatus(act)}
              </span>
              {act.status === "done" && (
                <a className="link" {...fileLook(`${url}/${act.id}/file`, ".pdf")}>
                  {t.open}
                </a>
              )}
            </li>
          ))}
        </ul>
      )}
      {acts && acts.length >= ACTS_SHOWN && <p className="muted">{a.last}</p>}
    </section>
  );
}
