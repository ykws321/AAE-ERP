import { useEffect, useState } from "react";
import { askFirst } from "../ask";
import { getJson, postJson } from "../api";
import { DOT, formatPhone } from "../format";
import { problemText, useAgain } from "../hooks";
import { t } from "../strings";
import { recipientLine, sampleText } from "../summary";
import type { SummaryState, TelegramState } from "../types";
import { FaultLine, KeptOption, Reading, SectionLink } from "../ui";
import type { Fault } from "../ui";

const s = t.summary;
const g = t.telegram;
const API = "/api/v1/summary";
const TELEGRAM = "/api/v1/telegram";

// Набор чисел сводки: кнопки-метки. Последнее число не снимается: пустой набор не бывает.
function MetricPicks(props: {
  all: string[];
  value: string[];
  label: string;
  disabled: boolean;
  onChange: (value: string[]) => void;
}) {
  const { all, value, label, disabled, onChange } = props;
  return (
    <div className="metric-picks" role="group" aria-label={label}>
      {all.map((key) => {
        const on = value.includes(key);
        return (
          <button
            key={key}
            type="button"
            className="price-chip"
            aria-pressed={on}
            disabled={disabled || (on && value.length === 1)}
            onClick={() => onChange(on ? value.filter((one) => one !== key) : [...value, key])}
          >
            {s.metrics[key] ?? key}
          </button>
        );
      })}
    </div>
  );
}

// Консоль: утренняя сводка в WhatsApp и Telegram (S55, S56). Обе выключены, пока их не включит
// владелец платформы. У каждого получателя свой набор чисел.
export function SummaryBlock({ turn }: { turn: number }) {
  const [state, setState] = useState<SummaryState | null>(null);
  const [chats, setChats] = useState<TelegramState | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  // Строка списка или форма, где отказал сервер: список получателей длиннее экрана телефона.
  const [fault, setFault] = useState<Fault>(null);
  const [busy, setBusy] = useState(false);
  const [person, setPerson] = useState("");
  const [phone, setPhone] = useState("");
  const [picked, setPicked] = useState<string[] | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([
      getJson<SummaryState>(`${API}/state`),
      getJson<TelegramState>(`${TELEGRAM}/state`),
    ])
      .then(([summary, telegram]) => {
        if (!active) return;
        setState(summary);
        setChats(telegram);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn, again]);

  async function run<Data>(at: string, work: () => Promise<Data>, apply: (data: Data) => void) {
    setBusy(true);
    setFault(null);
    try {
      apply(await work());
      return true;
    } catch (problem) {
      setFault({ at, text: problemText(problem) });
      return false;
    } finally {
      setBusy(false);
    }
  }

  const configure = (on: boolean, channel: number | null) =>
    run(
      "send",
      () => postJson<SummaryState>(`${API}/state`, { on, channel_id: channel }),
      setState,
    );

  async function add() {
    if (!state) return;
    const body = { user_id: Number(person), phone, metrics: picked ?? state.metrics };
    const done = await run(
      "add",
      () => postJson<SummaryState>(`${API}/recipients`, body),
      setState,
    );
    if (done) {
      setPerson("");
      setPhone("");
      setPicked(null);
    }
  }

  const all = state?.metrics ?? [];
  return (
    <section className="console-block">
      <h2>{s.block}</h2>
      <p className="muted">{s.blockHint}</p>
      {(error || !state) && <Reading error={error} onRetry={retry} />}
      {state && (
        <>
          <h3 aria-level={2}>{s.whatsapp}</h3>
          <p className="muted">{s.whatsappHint}</p>
          <ul className="keys">
            <li>
              <div>
                <b>{s.switchLine}</b>
                {state.channels.length === 0 ? (
                  <small>{s.noChannels}</small>
                ) : (
                  <label className="field summary-channel">
                    {s.from}
                    <select
                      value={state.channel_id ?? ""}
                      disabled={busy}
                      onChange={(event) =>
                        void configure(
                          state.on,
                          event.target.value ? Number(event.target.value) : null,
                        )
                      }
                    >
                      <option value="">{s.pickChannel}</option>
                      <KeptOption value={state.channel_id} among={state.channels} />
                      {state.channels.map((channel) => (
                        <option key={channel.id} value={channel.id}>
                          {channel.working ? channel.title : `${channel.title}\u00a0· ${s.offline}`}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </div>
              <span className={`badge ${state.on ? "state-on" : ""}`}>
                {state.on ? s.on : s.off}
              </span>
              <button
                className="ghost compact"
                type="button"
                disabled={
                  busy ||
                  (!state.on && (state.channel_id === null || state.recipients.length === 0))
                }
                onClick={() => void configure(!state.on, state.channel_id)}
              >
                {state.on ? s.turnOff : s.turnOn}
              </button>
              <FaultLine fault={fault} at="send" />
            </li>
            {state.recipients.map((row) => (
              <li key={row.id} className="summary-row">
                <div>
                  <b>{row.name}</b>
                  <small>
                    {formatPhone(row.phone)}
                    {DOT}
                    {recipientLine(row)}
                  </small>
                  {row.active && row.sees === false && <small>{s.unseen}</small>}
                </div>
                <button
                  className="ghost compact"
                  type="button"
                  disabled={busy}
                  aria-label={s.removeOf(row.name)}
                  onClick={async () => {
                    if (!(await askFirst(s.removeAsk(row.name)))) return;
                    void run(
                      `person/${row.id}`,
                      () => postJson<SummaryState>(`${API}/recipients/${row.id}/remove`, {}),
                      setState,
                    );
                  }}
                >
                  {s.remove}
                </button>
                <MetricPicks
                  all={all}
                  value={row.metrics}
                  label={s.numbersOf(row.name)}
                  disabled={busy}
                  onChange={(metrics) =>
                    void run(
                      `person/${row.id}`,
                      () => postJson<SummaryState>(`${API}/recipients/${row.id}`, { metrics }),
                      setState,
                    )
                  }
                />
                <FaultLine fault={fault} at={`person/${row.id}`} />
              </li>
            ))}
          </ul>
          {state.recipients.length === 0 && <p className="muted">{s.none}</p>}
          {state.recipients.length >= state.max ? (
            <p className="muted">{s.full(state.max)}</p>
          ) : (
            <div className="summary-add">
              <label className="field">
                {s.person}
                <select
                  value={person}
                  disabled={busy}
                  onChange={(event) => setPerson(event.target.value)}
                >
                  <option value="">{s.pickPerson}</option>
                  {state.people.map((one) => (
                    <option key={one.id} value={one.id}>
                      {one.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                {s.phone}
                <input
                  type="tel"
                  inputMode="tel"
                  autoComplete="off"
                  value={phone}
                  placeholder={s.phonePlaceholder}
                  disabled={busy}
                  onChange={(event) => setPhone(event.target.value)}
                />
              </label>
              <div className="summary-numbers">
                {state.people.find((one) => String(one.id) === person)?.sees === false && (
                  <p className="form-hint">{s.unseen}</p>
                )}
                <span>{s.numbers}</span>
                <MetricPicks
                  all={all}
                  value={picked ?? all}
                  label={s.numbers}
                  disabled={busy}
                  onChange={setPicked}
                />
                {state.sample && (
                  <>
                    <span>{s.sample}</span>
                    <p className="summary-sample">{sampleText(state.sample, picked ?? all)}</p>
                  </>
                )}
              </div>
              <button
                className="primary compact"
                type="button"
                disabled={busy || !person || !phone.trim()}
                onClick={() => void add()}
              >
                {s.add}
              </button>
              <FaultLine fault={fault} at="add" />
            </div>
          )}
        </>
      )}
      {chats && (
        <>
          <h3 aria-level={2}>{s.telegram}</h3>
          <p className="muted">{g.blockHint}</p>
          <ul className="keys">
            <li>
              <div>
                <b>{g.morning}</b>
                {chats.token_set ? (
                  <small>{g.tokenSet(chats.bot_name)}</small>
                ) : (
                  <small>
                    {g.noToken} <SectionLink section="console" view="keys" name={t.console.keys} />
                  </small>
                )}
              </div>
              <span className={`badge ${chats.on ? "state-on" : ""}`}>
                {chats.on ? s.on : s.off}
              </span>
              <button
                className="ghost compact"
                type="button"
                disabled={busy || (!chats.on && !chats.token_set)}
                onClick={() =>
                  void run(
                    "telegram",
                    () => postJson<TelegramState>(`${TELEGRAM}/state`, { on: !chats.on }),
                    setChats,
                  )
                }
              >
                {chats.on ? s.turnOff : s.turnOn}
              </button>
              <FaultLine fault={fault} at="telegram" />
            </li>
            {chats.links.map((chat) => (
              <li key={chat.id} className="summary-row">
                <div>
                  <b>{chat.name}</b>
                  {!chat.morning && <small>{g.morningOff}</small>}
                </div>
                <MetricPicks
                  all={all}
                  value={chat.metrics}
                  label={s.numbersOf(chat.name)}
                  disabled={busy}
                  onChange={(metrics) =>
                    void run(
                      `chat/${chat.id}`,
                      () =>
                        postJson<TelegramState>(`${TELEGRAM}/links/${chat.id}/metrics`, {
                          metrics,
                        }),
                      setChats,
                    )
                  }
                />
                <FaultLine fault={fault} at={`chat/${chat.id}`} />
              </li>
            ))}
          </ul>
          {chats.links.length === 0 && <p className="muted">{g.noChats}</p>}
        </>
      )}
    </section>
  );
}
