import { useEffect, useState } from "react";
import { Bell, X } from "lucide-react";
import {
  alertsState,
  checkAlerts,
  closeHint,
  hintClosed,
  turnOffAlerts,
  turnOnAlerts,
} from "../alerts";
import type { AlertsState } from "../alerts";
import { ApiError } from "../api";
import { problemText } from "../hooks";
import { t } from "../strings";
import { NoteLine } from "../ui";
import type { Note } from "../ui";

const a = t.alerts;

// Отказал не сервер CRM, а браузер: он не выдал адрес уведомлений.
const why = (problem: unknown) => (problem instanceof ApiError ? problemText(problem) : a.failed);

function useAlerts(who: number) {
  const [state, setState] = useState<AlertsState | null>(null);
  const [note, setNote] = useState<Note>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    alertsState(who)
      .then((found) => active && setState(found))
      .catch(() => active && setState("none"));
    return () => {
      active = false;
    };
  }, [who]);
  async function run(step: () => Promise<Note>) {
    setBusy(true);
    setNote(null);
    try {
      setNote(await step());
    } catch (problem) {
      setNote({ ok: false, text: why(problem) });
    } finally {
      setBusy(false);
    }
  }
  const turnOn = () =>
    run(async () => {
      const next = await turnOnAlerts(who);
      setState(next);
      return next === "on" ? { ok: true, text: a.turnedOn } : null;
    });
  return { state, setState, note, busy, run, turnOn };
}

// Профиль: уведомления этого устройства (T67).
export default function AlertsPart({ who }: { who: number }) {
  const { state, setState, note, busy, run, turnOn } = useAlerts(who);
  if (!state) return null;
  return (
    <section className="form">
      <h3>{a.title}</h3>
      <p className="form-hint">{a.states[state]}</p>
      <NoteLine note={note} />
      {state === "off" && (
        <div className="actions">
          <button
            className="primary compact"
            type="button"
            disabled={busy}
            onClick={() => void turnOn()}
          >
            {a.turnOn}
          </button>
        </div>
      )}
      {state === "on" && (
        <div className="actions">
          <button
            className="ghost"
            type="button"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                setState(await turnOffAlerts(who));
                return null;
              })
            }
          >
            {a.turnOff}
          </button>
          <button
            className="ghost"
            type="button"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                await checkAlerts();
                return { ok: true, text: a.checked };
              })
            }
          >
            {a.check}
          </button>
        </div>
      )}
    </section>
  );
}

// Итоги вопроса браузера. Постоянные: новая строка на каждый показ списка дёргала бы его к себе.
const TURNED_ON: Note = { ok: true, text: a.hintOn };
const BLOCKED: Note = { ok: false, text: a.states.blocked };

// «Сообщения»: 1 раз предлагает включить уведомления. Закрыли — остаётся в профиле.
export function AlertsHint({ who }: { who: number }) {
  const { state, note, busy, turnOn } = useAlerts(who);
  const [closed, setClosed] = useState(hintClosed);
  const [asked, setAsked] = useState(false);
  if (asked && state === "on") return <NoteLine note={TURNED_ON} />;
  if (asked && state === "blocked") return <NoteLine note={BLOCKED} />;
  if (closed || state !== "off") return null;
  return (
    <div className="alerts-hint" role="note">
      <Bell aria-hidden="true" />
      <div>
        {a.hint}
        <NoteLine note={note} />
        <button
          className="link"
          type="button"
          disabled={busy}
          onClick={() => {
            setAsked(true);
            void turnOn();
          }}
        >
          {a.hintTurnOn}
        </button>
      </div>
      <button
        className="icon-button"
        type="button"
        aria-label={a.hintClose}
        onClick={() => {
          closeHint();
          setClosed(true);
        }}
      >
        <X aria-hidden="true" />
      </button>
    </div>
  );
}
