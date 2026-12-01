import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import {
  ArrowLeft,
  Bot,
  BotOff,
  Lock,
  LockOpen,
  MessageSquareOff,
  Mic,
  Paperclip,
  Phone,
  PhoneIncoming,
  PhoneMissed,
  PhoneOff,
  Search,
  Send,
  Square,
  Trash,
  X,
} from "lucide-react";
import { getJson, postJson, upload } from "../api";
import type { Me } from "../api";
import { formatMoment, formatPhone } from "../format";
import { problemText, useDebounced } from "../hooks";
import { callText, errorText, lastLine, t } from "../strings";
import type { AgentPolicy, ChatChannels, ChatDialog, ChatFeed, ChatMessage } from "../types";
import {
  canRecord,
  clockText,
  fixDuration,
  MAX_SECONDS,
  useRecorder,
  voiceFileName,
} from "../voice";
import type { Recorded } from "../voice";
import { ErrorLine } from "../ui";
import DraftPanel from "./DraftPanel";
import Numbers from "./Numbers";

const API = "/api/v1/chat";
// Сервер не шлёт события сам: экран спрашивает список и ленту через эти паузы.
const LIST_EVERY = 10000;
const FEED_EVERY = 5000;

// Имя клиента из карточки. Экран показывает его, когда оно отличается от имени собеседника.
function clientLabel(dialog: ChatDialog): string {
  return dialog.client && dialog.client !== dialog.title ? dialog.client : "";
}

function Attachment({ message }: { message: ChatMessage }) {
  const media = message.media;
  if (!media) {
    return message.media_error ? <p className="msg-note">{t.chat.mediaLost}</p> : null;
  }
  if (message.kind === "image") {
    return (
      <a className="msg-media" href={media.url} target="_blank" rel="noreferrer">
        <img src={media.url} alt={media.name || t.chat.photo} loading="lazy" />
      </a>
    );
  }
  if (message.kind === "video") {
    return <video className="msg-media" src={media.url} controls preload="metadata" />;
  }
  if (message.kind === "voice" || message.kind === "audio") {
    return <audio src={media.url} controls preload="none" />;
  }
  return (
    <a className="msg-file" href={media.url} download={media.name || true}>
      <Paperclip aria-hidden="true" />
      <span>{media.name || media.mime}</span>
      <small className="num">{t.chat.size(media.size)}</small>
    </a>
  );
}

// Текст голосового: готовая расшифровка или кнопка «Расшифровать».
function Transcript(props: { message: ChatMessage; canAsk: boolean; onDone: () => void }) {
  const { message } = props;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (message.kind !== "voice" && message.kind !== "audio") return null;
  if (message.transcript) {
    return (
      <p className="msg-transcript">
        <small>{t.chat.transcript}</small>
        {message.transcript}
      </p>
    );
  }
  if (!props.canAsk || !message.media) return null;
  // Голосовое стоит в очереди расшифровки: текст появится сам.
  if (message.transcribing) return <p className="msg-note">{t.chat.transcribing}</p>;

  async function ask() {
    setBusy(true);
    try {
      await postJson(`${API}/messages/${message.id}/transcribe`);
      setError("");
      props.onDone();
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button className="link" type="button" disabled={busy} onClick={() => void ask()}>
        {busy ? t.chat.transcribing : t.chat.transcribe}
      </button>
      {error && <p className="msg-note">{error}</p>}
    </>
  );
}

const CALL_ICONS: Record<string, typeof Phone> = {
  missed: PhoneMissed,
  answered: PhoneIncoming,
  declined: PhoneOff,
};

// Звонок собеседника: 1 строка с итогом. Система на звонок не отвечает.
function Call({ message }: { message: ChatMessage }) {
  if (message.kind !== "call") return null;
  const Icon = CALL_ICONS[message.call_state] ?? Phone;
  return (
    <>
      <p className={`msg-call${message.call_state === "missed" ? " missed" : ""}`}>
        <Icon size={16} aria-hidden="true" />
        {callText(message.call_state, message.call_video)}
      </p>
      {message.call_state === "ended" && <p className="msg-note">{t.chat.callEnded}</p>}
    </>
  );
}

// Сообщение из системы, которое не ушло: причина и действия сотрудника.
function Waiting(props: { message: ChatMessage; onChange: () => void }) {
  const { message } = props;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const stuck = message.status === "failed" || message.status === "unsure";
  // Ответ агента в очереди номера сотрудник тоже может убрать.
  const ours = message.origin === "system" || message.origin === "agent";
  if (!ours || (message.status !== "queued" && !stuck)) return null;

  async function act(what: "cancel" | "retry") {
    setBusy(true);
    try {
      await postJson(`${API}/messages/${message.id}/${what}`);
      setError("");
      props.onChange();
    } catch (problem) {
      setError(problemText(problem));
      props.onChange(); // состояние сообщения могло измениться: лента читает его заново
    } finally {
      setBusy(false);
    }
  }

  const reason = message.status === "unsure" ? t.errors.send_unsure : errorText(message.fail);
  return (
    <>
      {stuck && <p className="msg-note msg-problem">{reason}</p>}
      {/* Отложенное сообщение первым ждёт минуты или часы: лента называет время. */}
      {message.held && <p className="msg-note num">{t.chat.dueAt(formatMoment(message.due_at))}</p>}
      <div className="msg-actions">
        {stuck && (
          <button className="link" type="button" disabled={busy} onClick={() => void act("retry")}>
            {t.chat.retrySend}
          </button>
        )}
        <button className="link" type="button" disabled={busy} onClick={() => void act("cancel")}>
          {stuck ? t.chat.dropMessage : t.chat.cancelSend}
        </button>
      </div>
      {error && <p className="msg-note">{error}</p>}
    </>
  );
}

function Bubble(props: { message: ChatMessage; canTranscribe: boolean; onChange: () => void }) {
  const { message } = props;
  const out = message.direction === "out";
  const from = message.origin === "system" ? message.author : t.chatOrigins[message.origin];
  const call = message.kind === "call";
  const empty = !call && !message.text && !message.media && !message.media_error;
  const stuck = message.status === "failed" || message.status === "unsure";
  return (
    <li className={`msg ${out ? "out" : "in"}${stuck ? " stuck" : ""}`}>
      <Call message={message} />
      <Attachment message={message} />
      <Transcript message={message} canAsk={props.canTranscribe} onDone={props.onChange} />
      {message.text && <p>{message.text}</p>}
      {empty && <p className="msg-note">{t.chat.other}</p>}
      <small className="num">
        {formatMoment(message.sent_at)}
        {out && from ? ` · ${from}` : ""}
        {out ? ` · ${t.chatStatus[message.status] ?? message.status}` : ""}
      </small>
      <Waiting message={message} onChange={props.onChange} />
    </li>
  );
}

function stopLabel(stopped: boolean, canLift: boolean): string {
  if (!stopped) return t.chat.stopSet;
  return canLift ? t.chat.stopLift : t.chat.stopKept;
}

function Feed(props: {
  dialogId: number;
  draftsOn: boolean;
  canLiftStop: boolean;
  reason: (dialog: ChatDialog) => string;
  onBack: () => void;
  onChange: () => void;
}) {
  const { dialogId, onChange } = props;
  const [feed, setFeed] = useState<ChatFeed | null>(null);
  const [older, setOlder] = useState<ChatMessage[]>([]);
  const [more, setMore] = useState(true);
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [voice, setVoice] = useState<Recorded | null>(null);
  const [error, setError] = useState("");
  const recorder = useRecorder(setVoice, (problem) => setError(t.chat.mic[problem]));
  const recording = recorder.seconds !== null;
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLLIElement>(null);
  const last = useRef(0);

  const [turn, setTurn] = useState(0);
  const reload = () => setTurn((value) => value + 1);

  useEffect(() => {
    let active = true;
    const load = () =>
      getJson<ChatFeed>(`${API}/dialogs/${dialogId}/messages`)
        .then((data) => {
          if (!active) return;
          setFeed(data);
          setError("");
          // Человек открыл диалог: счётчик новых сообщений идёт в 0.
          if (data.dialog.unread > 0) {
            postJson(`${API}/dialogs/${dialogId}/read`)
              .then(onChange)
              .catch(() => undefined);
          }
        })
        .catch((problem) => active && setError(problemText(problem)));
    void load();
    const timer = window.setInterval(() => void load(), FEED_EVERY);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [dialogId, onChange, turn]);

  // Новое сообщение в конце ленты: экран показывает его.
  const tail = feed?.items.at(-1)?.id ?? 0;
  useEffect(() => {
    if (tail !== last.current) {
      last.current = tail;
      end.current?.scrollIntoView({ block: "end" });
    }
  }, [tail]);

  const items = [
    ...older.filter((item) => !feed?.items.some((now) => now.id === item.id)),
    ...(feed?.items ?? []),
  ];

  async function loadOlder() {
    const first = items[0];
    if (!first) return;
    try {
      const page = await getJson<ChatFeed>(`${API}/dialogs/${dialogId}/messages`, {
        before: first.id,
      });
      setOlder((rows) => [...page.items, ...rows]);
      if (page.items.length === 0) setMore(false);
    } catch (problem) {
      setError(problemText(problem));
    }
  }

  async function act(run: () => Promise<unknown>) {
    setBusy(true);
    try {
      await run();
      setError("");
      reload();
      onChange();
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  // Запись ушла или её удалили: память браузера под запись освобождается.
  function dropVoice() {
    if (voice) URL.revokeObjectURL(voice.url);
    setVoice(null);
  }

  function send(event?: FormEvent) {
    event?.preventDefault();
    // Правила не пускают сообщение первым: причина стоит над полем ввода.
    if ((!text.trim() && !file && !voice) || busy || recording || feed?.compose.blocked) return;
    void act(async () => {
      if (voice) {
        const record = new File([voice.blob], voiceFileName(voice.type), { type: voice.type });
        await upload(`${API}/dialogs/${dialogId}/send-voice`, record);
        dropVoice();
      } else if (file) {
        await upload(`${API}/dialogs/${dialogId}/send-file`, file, { caption: text });
        setFile(null);
      } else {
        await postJson(`${API}/dialogs/${dialogId}/send`, { text });
      }
      setText("");
    });
  }

  function togglePersonal(dialog: ChatDialog) {
    if (!dialog.is_personal && !window.confirm(t.chat.personalAsk)) return;
    void act(async () => {
      await postJson(`${API}/dialogs/${dialogId}/personal`, { personal: !dialog.is_personal });
      setOlder([]);
    });
  }

  // «Ведёт человек»: агент не отвечает в этом диалоге.
  function toggleHuman(dialog: ChatDialog) {
    void act(() => postJson(`${API}/dialogs/${dialogId}/human`, { human: !dialog.human_only }));
  }

  // «Не писать первым»: отметку ставит сотрудник диалога, снимает руководитель.
  function toggleStop(stopped: boolean) {
    if (!window.confirm(stopped ? t.chat.stopLiftAsk : t.chat.stopAsk)) return;
    void act(() => postJson(`${API}/dialogs/${dialogId}/stop`, { stopped: !stopped }));
  }

  function onKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      send();
    }
  }

  const dialog = feed?.dialog;
  return (
    <section className="chat-feed" aria-label={dialog?.title || dialog?.phone || t.chat.dialogs}>
      <header className="chat-top">
        <button
          className="icon-button chat-back"
          type="button"
          aria-label={t.chat.back}
          title={t.chat.back}
          onClick={props.onBack}
        >
          <ArrowLeft aria-hidden="true" />
        </button>
        {dialog && (
          <>
            <div className="chat-who">
              <b>{dialog.title || formatPhone(dialog.phone) || dialog.channel}</b>
              <small className="num">
                {[
                  formatPhone(dialog.phone),
                  dialog.client_id ? clientLabel(dialog) : t.chat.noCard,
                  dialog.channel,
                  feed?.stopped ? t.chat.stopBadge : "",
                  dialog.human_only ? t.chat.humanBadge : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
            </div>
            {feed && !dialog.is_personal && (
              <button
                className="icon-button"
                type="button"
                aria-pressed={feed.stopped}
                aria-label={stopLabel(feed.stopped, props.canLiftStop)}
                title={stopLabel(feed.stopped, props.canLiftStop)}
                disabled={busy || (feed.stopped && !props.canLiftStop)}
                onClick={() => toggleStop(feed.stopped)}
              >
                <MessageSquareOff aria-hidden="true" />
              </button>
            )}
            {!dialog.is_personal && (
              <button
                className="icon-button"
                type="button"
                aria-pressed={dialog.human_only}
                aria-label={dialog.human_only ? t.chat.humanOn : t.chat.humanOff}
                title={dialog.human_only ? t.chat.humanOn : t.chat.humanOff}
                disabled={busy}
                onClick={() => toggleHuman(dialog)}
              >
                {dialog.human_only ? <BotOff aria-hidden="true" /> : <Bot aria-hidden="true" />}
              </button>
            )}
            <button
              className="icon-button"
              type="button"
              aria-pressed={dialog.is_personal}
              aria-label={dialog.is_personal ? t.chat.makeWork : t.chat.makePersonal}
              title={dialog.is_personal ? t.chat.makeWork : t.chat.makePersonal}
              disabled={busy}
              onClick={() => togglePersonal(dialog)}
            >
              {dialog.is_personal ? <Lock aria-hidden="true" /> : <LockOpen aria-hidden="true" />}
            </button>
          </>
        )}
      </header>
      {error && <ErrorLine text={error} onRetry={reload} />}
      {!feed && !error && <p className="muted">{t.loading}</p>}
      {feed && (
        <ol className="chat-msgs">
          {more && items.length >= 50 && (
            <li className="chat-more">
              <button className="ghost compact" type="button" onClick={() => void loadOlder()}>
                {t.chat.older}
              </button>
            </li>
          )}
          {items.length === 0 && (
            <li className="muted">
              {dialog?.is_personal ? t.chat.personalNote : t.chat.noMessages}
            </li>
          )}
          {items.map((message) => (
            <Bubble
              key={message.id}
              message={message}
              canTranscribe={feed.can_transcribe}
              onChange={reload}
            />
          ))}
          <li ref={end} aria-hidden="true" />
        </ol>
      )}
      {props.draftsOn && feed && dialog && !dialog.is_personal && (
        <DraftPanel
          dialogId={dialogId}
          waitingId={feed.items.at(-1)?.direction === "in" ? (feed.items.at(-1)?.id ?? 0) : 0}
          canSend={feed.can_send}
          onUse={setText}
        />
      )}
      {feed && dialog && feed.can_send && feed.compose.opener && (
        <p className={`chat-opener${feed.compose.blocked ? " blocked" : ""}`}>
          {feed.compose.blocked
            ? errorText(feed.compose.blocked)
            : [
                t.chat.openerHint,
                t.chat.openerLeft(feed.compose.left, feed.compose.limit),
                feed.compose.at ? t.chat.openerAt(formatMoment(feed.compose.at)) : "",
              ]
                .filter(Boolean)
                .join(" ")}
        </p>
      )}
      {feed && dialog && feed.can_send && (
        <form className="chat-send" onSubmit={send}>
          {(recording || voice) && (
            <div className="chat-voice">
              {recording ? (
                <>
                  <span className="rec-dot" aria-hidden="true" />
                  <span className="num" role="timer">
                    {t.chat.recording(clockText(recorder.seconds ?? 0), clockText(MAX_SECONDS))}
                  </span>
                  <button
                    className="icon-button"
                    type="button"
                    aria-label={t.chat.stopRecord}
                    title={t.chat.stopRecord}
                    onClick={recorder.stop}
                  >
                    <Square aria-hidden="true" />
                  </button>
                </>
              ) : (
                voice && (
                  <>
                    <audio
                      controls
                      preload="metadata"
                      src={voice.url}
                      aria-label={t.chat.voiceReady}
                      onLoadedMetadata={(event) => fixDuration(event.currentTarget)}
                    />
                    {/* Запись готова: её можно прослушать, удалить или отправить. */}
                    <button
                      className="icon-button"
                      type="button"
                      aria-label={t.chat.dropRecord}
                      title={t.chat.dropRecord}
                      onClick={dropVoice}
                    >
                      <Trash aria-hidden="true" />
                    </button>
                  </>
                )
              )}
            </div>
          )}
          {file && (
            <p className="chat-file">
              <Paperclip aria-hidden="true" />
              <span>{file.name}</span>
              <small className="num">{t.chat.size(file.size)}</small>
              <button
                className="icon-button"
                type="button"
                aria-label={t.chat.removeFile}
                title={t.chat.removeFile}
                onClick={() => setFile(null)}
              >
                <X aria-hidden="true" />
              </button>
            </p>
          )}
          <input
            ref={picker}
            type="file"
            hidden
            accept=".jpg,.jpeg,.png,.webp,.pdf,.doc,.docx,.xls,.xlsx,.csv,.txt,.mp4,.mp3,.ogg,.m4a"
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null);
              event.target.value = "";
            }}
          />
          <button
            className="icon-button"
            type="button"
            aria-label={t.chat.attach}
            title={t.chat.attach}
            disabled={recording || Boolean(voice)}
            onClick={() => picker.current?.click()}
          >
            <Paperclip aria-hidden="true" />
          </button>
          {/* Микрофон браузер даёт только по HTTPS: по адресу http кнопки нет. */}
          {canRecord() && (
            <button
              className="icon-button"
              type="button"
              aria-label={t.chat.record}
              title={t.chat.record}
              disabled={
                busy || recording || Boolean(voice) || Boolean(file) || Boolean(text.trim())
              }
              onClick={() => {
                setError("");
                void recorder.start();
              }}
            >
              <Mic aria-hidden="true" />
            </button>
          )}
          {!recording && !voice && (
            <textarea
              rows={2}
              value={text}
              maxLength={4000}
              aria-label={file ? t.chat.caption : t.chat.message}
              placeholder={file ? t.chat.caption : t.chat.message}
              onChange={(event) => setText(event.target.value)}
              onKeyDown={onKey}
            />
          )}
          <button
            className="primary compact"
            type="submit"
            disabled={
              busy ||
              recording ||
              (!text.trim() && !file && !voice) ||
              Boolean(feed.compose.blocked)
            }
          >
            <Send aria-hidden="true" />
            {feed.compose.opener ? t.chat.sendFirst : t.chat.send}
          </button>
        </form>
      )}
      {feed && dialog && !feed.can_send && <p className="chat-closed">{props.reason(dialog)}</p>}
    </section>
  );
}

// «Сообщения»: диалоги номеров, к которым у человека есть доступ, и экран номеров.
export default function Chat({ me, startWith }: { me: Me; startWith?: number | null }) {
  const [view, setView] = useState<"dialogs" | "numbers">("dialogs");
  const [channels, setChannels] = useState<ChatChannels | null>(null);
  const [dialogs, setDialogs] = useState<ChatDialog[] | null>(null);
  const [channel, setChannel] = useState("");
  const [text, setText] = useState("");
  const query = useDebounced(text);
  const [open, setOpen] = useState<number | null>(startWith ?? null);
  const [error, setError] = useState("");
  const [turn, setTurn] = useState(0);
  const reload = useCallback(() => setTurn((value) => value + 1), []);

  useEffect(() => {
    let active = true;
    getJson<ChatChannels>(`${API}/channels`)
      .then((data) => active && setChannels(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn, view]);

  useEffect(() => {
    let active = true;
    const load = () =>
      getJson<{ items: ChatDialog[] }>(`${API}/dialogs`, { channel_id: channel, q: query })
        .then((data) => {
          if (active) {
            setDialogs(data.items);
            setError("");
          }
        })
        .catch((problem) => active && setError(problemText(problem)));
    void load();
    const timer = window.setInterval(() => void load(), LIST_EVERY);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [channel, query, turn]);

  // Черновики агента включает владелец платформы в консоли.
  const [draftsOn, setDraftsOn] = useState(false);
  useEffect(() => {
    let active = true;
    getJson<AgentPolicy>("/api/v1/agent/policy")
      .then((policy) => active && setDraftsOn(policy.drafts_on))
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  // Почему из системы нельзя ответить: личный диалог, режим чтения или номер не подключён.
  const reason = useCallback(
    (dialog: ChatDialog) => {
      if (dialog.is_personal) return t.errors.personal_dialog;
      const number = channels?.items.find((item) => item.id === dialog.channel_id);
      return number && number.mode !== "send" ? t.errors.mirror_mode : t.errors.channel_offline;
    },
    [channels],
  );

  return (
    <>
      <div className="section-head">
        <h1>{t.menu.chat}</h1>
        <span className="switch" role="group" aria-label={t.menu.chat}>
          <button
            type="button"
            aria-pressed={view === "dialogs"}
            onClick={() => setView("dialogs")}
          >
            {t.chat.dialogs}
          </button>
          <button
            type="button"
            aria-pressed={view === "numbers"}
            onClick={() => setView("numbers")}
          >
            {t.chat.numbers}
          </button>
        </span>
      </div>
      {view === "numbers" && <Numbers me={me} data={channels} onChange={reload} />}
      {view === "dialogs" && (
        <div className={open === null ? "chat" : "chat opened"}>
          <section className="chat-list" aria-label={t.chat.dialogs}>
            <div className="toolbar">
              <label className="search">
                <Search aria-hidden="true" />
                <input
                  type="search"
                  value={text}
                  placeholder={t.chat.search}
                  aria-label={t.search}
                  onChange={(event) => setText(event.target.value)}
                />
              </label>
              <select
                value={channel}
                aria-label={t.chat.numbers}
                onChange={(event) => setChannel(event.target.value)}
              >
                <option value="">{t.chat.allNumbers}</option>
                {(channels?.items ?? []).map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.title}
                  </option>
                ))}
              </select>
            </div>
            {error && <ErrorLine text={error} onRetry={reload} />}
            {!dialogs && !error && <p className="muted">{t.loading}</p>}
            {dialogs && dialogs.length === 0 && (
              <p className="muted">
                {channels?.items.length === 0 ? t.chat.noNumbersForYou : t.chat.noDialogs}
              </p>
            )}
            <ul className="chat-rows">
              {(dialogs ?? []).map((dialog) => (
                <li key={dialog.id}>
                  <button
                    type="button"
                    className="chat-row"
                    aria-current={open === dialog.id}
                    onClick={() => setOpen(dialog.id)}
                  >
                    <b>{dialog.title || formatPhone(dialog.phone) || dialog.channel}</b>
                    <small className="num">{formatMoment(dialog.last_at)}</small>
                    <span>
                      {dialog.is_personal
                        ? t.chat.personal
                        : lastLine(dialog.last_text, dialog.last_kind)}
                    </span>
                    {dialog.unread > 0 && (
                      <i className="num" aria-label={t.chat.unread(dialog.unread)}>
                        {dialog.unread}
                      </i>
                    )}
                    <small>{[dialog.client, dialog.channel].filter(Boolean).join(" · ")}</small>
                  </button>
                </li>
              ))}
            </ul>
          </section>
          {open === null ? (
            <p className="chat-feed chat-empty muted">{t.chat.choose}</p>
          ) : (
            <Feed
              key={open}
              dialogId={open}
              draftsOn={draftsOn}
              canLiftStop={me.actions.includes("chat.numbers")}
              reason={reason}
              onBack={() => setOpen(null)}
              onChange={reload}
            />
          )}
        </div>
      )}
    </>
  );
}
