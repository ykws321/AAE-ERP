import { useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  ArrowLeft,
  Bot,
  BotOff,
  ChevronDown,
  Copy,
  Ellipsis,
  Forward,
  Lock,
  LockOpen,
  MessageSquareOff,
  PanelRight,
  Paperclip,
  Phone,
  PhoneIncoming,
  PhoneMissed,
  PhoneOff,
  Pin,
  Search,
  Star,
  UserRound,
  X,
} from "lucide-react";
import { askFirst } from "../ask";
import { getJson, postJson } from "../api";
import type { Me } from "../api";
import { dialogFacts, dialogName, freshFacts, nameText } from "../dialogName";
import { DOT, formatMoment, formatShort } from "../format";
import {
  problemText,
  useCurrentInView,
  useDebounced,
  usePhone,
  useSize,
  useStaysAtEnd,
} from "../hooks";
import { useGuide } from "../guide";
import { useLayer } from "../place";
import { dialogLabel, labelClass, labelTitle } from "../labels";
import { fileLook } from "../links";
import {
  canForward,
  chooseHint,
  copyText,
  heldAbove,
  joinTexts,
  meets,
  noNumbersText,
  opensUp,
  plainText,
  toggleId,
  whyEmpty,
} from "../messages";
import { GoView, TellUnread, useViews } from "../nav";
import type { ViewItem } from "../nav";
import { callText, errorText, lastLine, t } from "../strings";
import type {
  AgentPolicy,
  ChatChannels,
  ChatDialog,
  ChatFeed,
  ChatMessage,
  ChatQuote,
  ChatStart,
} from "../types";
import { draftText, keepDraft } from "../typed";
import { Empty, ErrorLine, KeptOption, ListMore, PageTitle, Reading } from "../ui";
import { AlertsHint } from "./AlertsPart";
import Composer from "./Composer";
import DraftPanel from "./DraftPanel";
import ForwardWindow from "./ForwardWindow";
import LinkedText from "./LinkedText";
import MessageMenu from "./MessageMenu";
import PhoneLink from "./PhoneLink";
import type { MenuAction } from "./MessageMenu";
import VoicePlayer from "./VoicePlayer";
import Numbers from "./Numbers";
import ClientPanel from "./ClientPanel";
import { useProfile } from "../panel";
import { seenValue, useKept, useSeen } from "../place";

const API = "/api/v1/chat";
// Сервер не шлёт события сам: экран спрашивает список и ленту через эти паузы.
const LIST_EVERY = 10000;
const CHANNELS_EVERY = 5 * 60_000; // сервер читает состояние номеров раз в 5 минут
const FEED_EVERY = 5000;
// Предел сервера: channels.MAX_STARRED.
const STARRED_SHOWN = 50;

function Attachment({ message, mail = false }: { message: ChatMessage; mail?: boolean }) {
  const media = message.media;
  const [broken, setBroken] = useState(false);
  const [loaded, setLoaded] = useState(false);
  if (!media) {
    if (!message.media_error) return null;
    // Вложение письма система не сохранила: оно больше предела или пустое (S25).
    return <p className="msg-note">{mail ? t.chat.mediaLostMail : t.chat.mediaLost}</p>;
  }
  // Файл есть в списке, но не открылся: вместо значка битой картинки — причина и что сделать.
  if (broken) return <p className="msg-note">{t.chat.mediaBroken}</p>;
  if (message.kind === "image") {
    return (
      <a
        className={loaded ? "msg-media" : "msg-media waiting"}
        href={media.url}
        target="_blank"
        rel="noreferrer"
      >
        <img
          src={media.url}
          alt={(mail && media.name) || t.chat.photo}
          loading="lazy"
          onLoad={() => setLoaded(true)}
          onError={() => setBroken(true)}
        />
      </a>
    );
  }
  if (message.kind === "video") {
    return (
      <video
        className="msg-media"
        src={media.url}
        controls
        preload="metadata"
        onError={() => setBroken(true)}
      />
    );
  }
  if (message.kind === "voice" || message.kind === "audio") {
    return <VoicePlayer src={media.url} />;
  }
  // Чек и реквизиты читают сразу: PDF открывает вкладка. «Сохранить как» — в меню сообщения.
  const paper = media.mime === "application/pdf";
  const save = { href: media.url, download: media.name || true };
  return (
    <a className="msg-file" {...(paper ? fileLook(media.url, ".pdf") : save)}>
      <Paperclip aria-hidden="true" />
      <span>{media.name || media.mime}</span>
      <small className="num">{t.chat.size(media.size)}</small>
    </a>
  );
}

// Карточки контактов: имя, телефон и компания. Кнопки «написать» на карточке нет.
function Contacts({ message }: { message: ChatMessage }) {
  if (message.kind !== "contact" || message.contacts.length === 0) return null;
  return (
    <ul className="msg-contacts" aria-label={t.chat.contactCard}>
      {message.contacts.map((card, index) => (
        <li key={`${card.phone}-${index}`}>
          <UserRound aria-hidden="true" />
          <span>
            <b>{card.name || t.chat.contactCard}</b>
            {card.phone && (
              <small>
                <PhoneLink phone={card.phone} />
              </small>
            )}
            {card.company && <small>{card.company}</small>}
          </span>
        </li>
      ))}
    </ul>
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

  // Расшифровка идёт заданием (T30): отказ службы лента показывает причиной, кнопка — повтор.
  return (
    <>
      <button className="link" type="button" disabled={busy} onClick={() => void ask()}>
        {busy ? t.chat.transcribing : t.chat.transcribe}
      </button>
      {error ? (
        <ErrorLine text={error} />
      ) : (
        message.transcript_error && (
          <p className="msg-note msg-problem">{errorText(message.transcript_error)}</p>
        )
      )}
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
      {error && <ErrorLine text={error} />}
    </>
  );
}

// Кто написал сообщение-цитату: собеседник диалога или компания.
function whoOf(quote: { direction: string; author: string }, dialog?: ChatDialog): string {
  if (quote.direction === "in") return dialog?.title ? dialogName(dialog) : t.chat.quoteClient;
  return quote.author || t.chat.quoteCompany;
}

// Удалённое у всех сотрудник видит: текст остаётся в системе (limits.md, п. 1).
function quoteLine(quote: ChatQuote): string {
  return lastLine(quote.text, quote.kind);
}

// Реакции под пузырём. Свою реакцию компания снимает нажатием.
function Reactions(props: {
  message: ChatMessage;
  canSend: boolean;
  onReact: (e: string) => void;
}) {
  const { client, company } = props.message.reactions;
  if (!client && !company) return null;
  return (
    <span className="msg-reactions">
      {client && (
        <span role="img" aria-label={`${t.chat.quoteClient}: ${client}`}>
          {client}
        </span>
      )}
      {company && props.canSend && (
        <button
          type="button"
          aria-label={t.chat.removeReaction}
          title={t.chat.removeReaction}
          onClick={(event) => {
            event.stopPropagation();
            props.onReact("");
          }}
        >
          {company}
        </button>
      )}
      {company && !props.canSend && (
        <span role="img" aria-label={`${t.chat.quoteCompany}: ${company}`}>
          {company}
        </span>
      )}
    </span>
  );
}

function Bubble(props: {
  message: ChatMessage;
  dialog?: ChatDialog;
  canTranscribe: boolean;
  canSend: boolean;
  canNote: boolean;
  menu: { up: boolean } | null;
  selecting: boolean;
  picked: boolean;
  flash: boolean;
  onMenu: (message: ChatMessage, anchor: HTMLElement | null) => void;
  onCloseMenu: () => void;
  onAction: (message: ChatMessage, action: MenuAction) => void;
  onReact: (message: ChatMessage, emoji: string) => void;
  onPick: (message: ChatMessage) => void;
  onJump: (id: number) => void;
  onChange: () => void;
}) {
  const { message } = props;
  const [first, setFirst] = useState(false);
  const out = message.direction === "out";
  const from = message.origin === "system" ? message.author : t.chatOrigins[message.origin];
  const call = message.kind === "call";
  const card = message.kind === "contact" && message.contacts.length > 0;
  const empty = !call && !card && !message.text && !message.media && !message.media_error;
  const stuck = message.status === "failed" || message.status === "unsure";
  const box = useRef<HTMLLIElement>(null);
  const classes = [
    "msg",
    out ? "out" : "in",
    stuck ? "stuck" : "",
    props.picked ? "picked" : "",
    props.flash ? "flash" : "",
    message.deleted ? "gone" : "",
  ];
  return (
    <li
      ref={box}
      id={`msg-${message.id}`}
      className={classes.filter(Boolean).join(" ")}
      onContextMenu={(event) => {
        if (props.selecting) return;
        event.preventDefault();
        props.onMenu(message, box.current);
      }}
      onClick={props.selecting && !call ? () => props.onPick(message) : undefined}
    >
      {props.selecting && !call && (
        <input
          className="msg-pick"
          type="checkbox"
          checked={props.picked}
          aria-label={t.chat.selectOne(formatMoment(message.sent_at))}
          onClick={(event) => event.stopPropagation()}
          onChange={() => props.onPick(message)}
        />
      )}
      {!props.selecting && (
        <button
          className="msg-more"
          type="button"
          aria-label={t.chat.actions}
          title={t.chat.actions}
          aria-haspopup="menu"
          aria-expanded={props.menu !== null}
          onClick={() => (props.menu ? props.onCloseMenu() : props.onMenu(message, box.current))}
        >
          <ChevronDown aria-hidden="true" />
        </button>
      )}
      {message.forwarded && (
        <p className="msg-forwarded">
          <Forward aria-hidden="true" />
          {t.chat.forwarded}
        </p>
      )}
      {message.quote && (
        <button
          className="msg-quote"
          type="button"
          onClick={(event) => {
            event.stopPropagation();
            props.onJump(message.quote?.id ?? 0);
          }}
        >
          <b>{whoOf(message.quote, props.dialog)}</b>
          <span className={message.quote.deleted ? "gone" : undefined}>
            {quoteLine(message.quote)}
          </span>
        </button>
      )}
      {message.deleted && <p className="msg-note">{t.chat.deletedBy[message.deleted]}</p>}
      <Call message={message} />
      <Contacts message={message} />
      <Attachment message={message} mail={props.dialog?.channel_kind === "email"} />
      <Transcript message={message} canAsk={props.canTranscribe} onDone={props.onChange} />
      {message.subject && message.kind === "text" && (
        <p className="msg-subject">{message.subject}</p>
      )}
      {message.text && <p>{props.selecting ? message.text : <LinkedText text={message.text} />}</p>}
      {first && message.original_text && (
        <p className="msg-note">{t.chat.firstText(message.original_text)}</p>
      )}
      {empty && (
        <p className="msg-note">{t.chat.noText[props.dialog?.channel_kind ?? "whatsapp"]}</p>
      )}
      <small className="num msg-meta">
        {message.pinned && <Pin role="img" aria-label={t.chat.pinnedMark} />}
        {message.starred && <Star role="img" aria-label={t.chat.starredMark} />}
        {formatMoment(message.sent_at)}
        {out && from ? `\u00a0· ${from}` : ""}
        {out ? `\u00a0· ${t.chatStatus[message.status] ?? message.status}` : ""}
        {message.edited && (
          <>
            {"\u00a0· "}
            <button
              className="link"
              type="button"
              aria-expanded={first}
              title={message.original_text ? t.chat.firstText(message.original_text) : undefined}
              onClick={(event) => {
                event.stopPropagation();
                setFirst(!first);
              }}
            >
              {t.chat.edited}
            </button>
          </>
        )}
      </small>
      <Reactions
        message={message}
        canSend={props.canSend}
        onReact={(emoji) => props.onReact(message, emoji)}
      />
      <Waiting message={message} onChange={props.onChange} />
      {props.menu && (
        <MessageMenu
          message={message}
          canSend={props.canSend}
          canNote={props.canNote}
          messenger={props.dialog?.channel_kind === "whatsapp"}
          up={props.menu.up}
          onReact={(emoji) => props.onReact(message, emoji)}
          onAction={(action) => props.onAction(message, action)}
          onClose={props.onCloseMenu}
        />
      )}
    </li>
  );
}

function stopLabel(stopped: boolean, canLift: boolean): string {
  if (!stopped) return t.chat.stopSet;
  return canLift ? t.chat.stopLift : t.chat.stopKept;
}

// Имя открытого диалога — заголовок: на телефоне список и его заголовок скрыты, другого нет.
function DialogHeading({ name }: { name: string }) {
  return (
    <b role="heading" aria-level={usePhone() ? 1 : 2}>
      {name}
    </b>
  );
}

function Feed(props: {
  me: Me;
  dialogId: number;
  // Строка списка: имя стоит в шапке сразу, а не после ответа (T62).
  row?: ChatDialog;
  // Карточка клиента справа (S62): видна тому, у кого есть раздел «Клиенты».
  canProfile: boolean;
  profile: boolean;
  onProfile: (open: boolean) => void;
  draftsOn: boolean;
  canLiftStop: boolean;
  canNote: boolean;
  canPrice: boolean;
  canPriceList: boolean;
  reason: (dialog: ChatDialog) => ReactNode;
  onBack: () => void;
  onChange: () => void;
}) {
  const { dialogId, onChange } = props;
  const [feed, setFeed] = useState<ChatFeed | null>(null);
  useGuide("dialog", feed !== null);
  const [older, setOlder] = useState<ChatMessage[]>([]);
  const [more, setMore] = useState(true);
  const fed = useRef<ChatMessage[]>([]); // прошлая страница ленты
  const [text, setText] = useState(() => draftText(dialogId));
  const [error, setError] = useState("");
  // Лента читается раз в 5 секунд: своя ошибка уходит с первым ответом, а «не отправлено» стоит,
  // пока человек не нажмёт кнопку снова. «Повторить» — только для чтения.
  const [lost, setLost] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLLIElement>(null);
  const last = useRef(0);
  // Действия с сообщением (S29): меню, ответ, правка, выбор, пересылка, закреплённые.
  const [menu, setMenu] = useState<{ id: number; up: boolean } | null>(null);
  const [reply, setReply] = useState<ChatMessage | null>(null);
  const [editing, setEditing] = useState<ChatMessage | null>(null);
  const [selecting, setSelecting] = useState(false);
  const [picked, setPicked] = useState<number[]>([]);
  const [forwarding, setForwarding] = useState<number[] | null>(null);
  const [notice, setNotice] = useState("");
  const [flash, setFlash] = useState(0);
  const [pinAt, setPinAt] = useState(0);
  const [starredOpen, setStarredOpen] = useState(false);
  const [toolsOpen, setToolsOpen] = useState(false);

  const [turn, setTurn] = useState(0);
  const reload = () => setTurn((value) => value + 1);

  useEffect(() => {
    let active = true;
    const load = () =>
      getJson<ChatFeed>(`${API}/dialogs/${dialogId}/messages`)
        .then((data) => {
          if (!active) return;
          const before = fed.current;
          fed.current = data.items;
          setFeed(data);
          setOlder((rows) => heldAbove([...rows, ...before], data.items));
          if (before.length > 0 && !meets(before, data.items)) setMore(true);
          setLost("");
          // Человек открыл диалог: счётчик новых сообщений идёт в 0.
          if (data.dialog.unread > 0) {
            postJson(`${API}/dialogs/${dialogId}/read`)
              .then(onChange)
              .catch(() => undefined);
          }
        })
        .catch((problem) => active && setLost(problemText(problem)));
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
  const lines = useStaysAtEnd<HTMLOListElement>(`${items.length}:${tail}`);

  async function loadOlder() {
    const first = items[0];
    if (!first) return;
    setError("");
    try {
      const page = await getJson<ChatFeed>(`${API}/dialogs/${dialogId}/messages`, {
        before: first.id,
      });
      // Пока страница шла, лента могла начаться заново: чужое место она не занимает.
      setOlder((rows) =>
        (rows[0] ?? fed.current[0])?.id === first.id ? [...page.items, ...rows] : rows,
      );
      if (page.items.length === 0) setMore(false);
    } catch (problem) {
      setError(problemText(problem));
    }
  }

  const act = useCallback(
    async (run: () => Promise<unknown>) => {
      setBusy(true);
      setError("");
      try {
        await run();
        reload();
        onChange();
      } catch (problem) {
        setError(problemText(problem));
      } finally {
        setBusy(false);
      }
    },
    [onChange],
  );

  // Короткая строка итога: «скопировано», «в заметке». Гаснет сама.
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 4000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  // Подсветка сообщения, к которому перешёл человек: цитата, закреплённое, избранное.
  useEffect(() => {
    if (!flash) return;
    const timer = window.setTimeout(() => setFlash(0), 1600);
    return () => window.clearTimeout(timer);
  }, [flash]);

  function jump(id: number) {
    const target = document.getElementById(`msg-${id}`);
    if (!target) {
      setNotice(t.chat.notLoaded);
      return;
    }
    target.scrollIntoView({ block: "center", behavior: "smooth" });
    setFlash(id);
  }

  function openMenu(message: ChatMessage, anchor: HTMLElement | null) {
    const bottom = anchor?.getBoundingClientRect().bottom ?? 0;
    setMenu({ id: message.id, up: opensUp(bottom, window.innerHeight) });
  }

  // Недописанный ответ ждёт в своём диалоге (D-210). Правка отправленного — не ответ.
  function write(value: string) {
    setText(value);
    if (!editing) keepDraft(dialogId, { text: value });
  }

  function stopEditing() {
    setEditing(null);
    setText(draftText(dialogId));
  }

  async function copy(value: string) {
    setNotice((await copyText(value)) ? t.chat.copied : t.chat.copyFailed);
  }

  function react(message: ChatMessage, emoji: string) {
    setMenu(null);
    void act(() => postJson(`${API}/messages/${message.id}/react`, { emoji }));
  }

  async function onAction(message: ChatMessage, action: MenuAction) {
    setMenu(null);
    const url = `${API}/messages/${message.id}`;
    if (action === "reply") {
      if (editing) stopEditing();
      setReply(message);
    } else if (action === "copy") {
      void copy(plainText(message));
    } else if (action === "forward") {
      setForwarding([message.id]);
    } else if (action === "pin") {
      void act(() => postJson(`${url}/pin`, { on: !message.pinned }));
    } else if (action === "star") {
      void act(() => postJson(`${url}/star`, { on: !message.starred }));
    } else if (action === "edit") {
      setReply(null);
      setEditing(message);
      setText(message.text);
    } else if (action === "note") {
      void act(async () => {
        await postJson(`${url}/to-note`);
        setNotice(t.chat.noted);
      });
    } else if (action === "select") {
      setSelecting(true);
      setPicked([message.id]);
    } else if (action === "delete" && (await askFirst(t.chat.deleteAsk))) {
      void act(() => postJson(`${url}/delete`));
    }
  }

  function endSelect() {
    setSelecting(false);
    setPicked([]);
  }

  const chosen = items.filter((item) => picked.includes(item.id));

  function starChosen() {
    const ids = chosen.filter((item) => !item.starred).map((item) => item.id);
    void act(async () => {
      for (const id of ids) await postJson(`${API}/messages/${id}/star`, { on: true });
      endSelect();
    });
  }

  async function togglePersonal(dialog: ChatDialog) {
    if (!dialog.is_personal && !(await askFirst(t.chat.personalAsk))) return;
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
  async function toggleStop(stopped: boolean) {
    if (!(await askFirst(stopped ? t.chat.stopLiftAsk : t.chat.stopAsk))) return;
    void act(() => postJson(`${API}/dialogs/${dialogId}/stop`, { stopped: !stopped }));
  }

  const dialog = feed?.dialog;
  const called = dialog ?? props.row;
  const withProfile = Boolean(dialog && props.canProfile && !dialog.is_staff);
  return (
    <>
      <section className="chat-feed" aria-label={called ? dialogName(called) : t.chat.dialogs}>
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
          {!dialog && called && (
            <div className="chat-who">
              <DialogHeading name={dialogName(called)} />
            </div>
          )}
          {dialog && (
            <>
              <div className="chat-who">
                <DialogHeading name={dialogName(dialog)} />
                <small className="num">
                  {dialogFacts(dialog, [
                    dialog.is_staff
                      ? t.chat.staffBadge
                      : dialog.client_id
                        ? dialog.client
                        : t.chat.noCard,
                    dialog.contact ?? "",
                    dialog.channel,
                    feed?.stopped ? t.chat.stopBadge : "",
                    dialog.human_only && !dialog.is_staff ? t.chat.humanBadge : "",
                  ]).join(DOT)}
                </small>
              </div>
              {withProfile && (
                <button
                  className="icon-button chat-profile-toggle"
                  type="button"
                  aria-pressed={props.profile}
                  aria-label={props.profile ? t.chat.profileHide : t.chat.profileShow}
                  title={props.profile ? t.chat.profileHide : t.chat.profileShow}
                  onClick={() => props.onProfile(!props.profile)}
                >
                  <PanelRight aria-hidden="true" />
                </button>
              )}
              {/* На телефоне кнопки диалога уходят в меню «Ещё»: имени диалога нужно место. */}
              <button
                className="icon-button chat-tools-toggle"
                type="button"
                aria-label={t.chat.more}
                title={t.chat.more}
                aria-expanded={toolsOpen}
                aria-controls={`chat-tools-${dialogId}`}
                onClick={() => setToolsOpen(!toolsOpen)}
              >
                <Ellipsis aria-hidden="true" />
              </button>
              <div
                id={`chat-tools-${dialogId}`}
                className={toolsOpen ? "chat-tools open" : "chat-tools"}
                onClick={() => setToolsOpen(false)}
                onKeyDown={(event) => event.key === "Escape" && setToolsOpen(false)}
              >
                {feed && !dialog.is_personal && (
                  <button
                    className="icon-button"
                    type="button"
                    aria-pressed={starredOpen}
                    aria-label={t.chat.starredTitle}
                    title={t.chat.starredTitle}
                    onClick={() => setStarredOpen(!starredOpen)}
                  >
                    <Star aria-hidden="true" />
                    <span className="chat-tool-label">{t.chat.starredTitle}</span>
                  </button>
                )}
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
                    <span className="chat-tool-label">{t.chat.toolStop}</span>
                  </button>
                )}
                {!dialog.is_personal && !dialog.is_staff && (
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
                    <span className="chat-tool-label">{t.chat.toolHuman}</span>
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
                  {dialog.is_personal ? (
                    <Lock aria-hidden="true" />
                  ) : (
                    <LockOpen aria-hidden="true" />
                  )}
                  <span className="chat-tool-label">{t.chat.personal}</span>
                </button>
              </div>
            </>
          )}
        </header>
        {feed && feed.pinned.length > 0 && (
          <button
            className="chat-pinned"
            type="button"
            aria-label={t.chat.nextPinned}
            onClick={() => {
              const index = pinAt % feed.pinned.length;
              jump(feed.pinned[index].id);
              setPinAt(index + 1);
            }}
          >
            <Pin aria-hidden="true" />
            <span>
              <small className="num">
                {t.chat.pinnedLine((pinAt % feed.pinned.length) + 1, feed.pinned.length)}
              </small>
              {quoteLine(feed.pinned[pinAt % feed.pinned.length])}
            </span>
          </button>
        )}
        {feed && starredOpen && (
          <section className="chat-starred" aria-label={t.chat.starredTitle}>
            <b>{t.chat.starredTitle}</b>
            {feed.starred.length === 0 && <p className="muted">{t.chat.noStarred}</p>}
            {feed.starred.map((row) => (
              <button key={row.id} type="button" onClick={() => jump(row.id)}>
                <small className="num">
                  {formatMoment(row.sent_at)}
                  {DOT}
                  {whoOf(row, dialog)}
                </small>
                <span>{quoteLine(row)}</span>
              </button>
            ))}
            {feed.starred.length >= STARRED_SHOWN && <p className="muted">{t.chat.starredCut}</p>}
          </section>
        )}
        {error && <ErrorLine text={error} />}
        {(lost || !feed) && <Reading error={lost} onRetry={reload} />}
        {feed && (
          <ol className={selecting ? "chat-msgs selecting" : "chat-msgs"} ref={lines}>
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
                dialog={dialog}
                canTranscribe={feed.can_transcribe}
                canSend={feed.can_send}
                canNote={props.canNote && Boolean(dialog?.client_id)}
                menu={menu?.id === message.id ? menu : null}
                selecting={selecting}
                picked={picked.includes(message.id)}
                flash={flash === message.id}
                onMenu={openMenu}
                onCloseMenu={() => setMenu(null)}
                onAction={onAction}
                onReact={react}
                onPick={(row) => setPicked((ids) => toggleId(ids, row.id))}
                onJump={jump}
                onChange={reload}
              />
            ))}
            <li ref={end} aria-hidden="true" />
          </ol>
        )}
        {notice && (
          <p className="chat-opener" role="status">
            {notice}
          </p>
        )}
        {selecting && (
          <div
            className="chat-select-bar"
            role="toolbar"
            aria-label={t.chat.selected(picked.length)}
          >
            <button
              className="icon-button"
              type="button"
              aria-label={t.chat.cancelSelect}
              title={t.chat.cancelSelect}
              onClick={endSelect}
            >
              <X aria-hidden="true" />
            </button>
            <span className="num">{t.chat.selected(picked.length)}</span>
            <button
              className="icon-button"
              type="button"
              aria-label={t.chat.copy}
              title={t.chat.copy}
              disabled={!joinTexts(chosen)}
              onClick={() => {
                void copy(joinTexts(chosen));
                endSelect();
              }}
            >
              <Copy aria-hidden="true" />
            </button>
            <button
              className="icon-button"
              type="button"
              aria-label={t.chat.star}
              title={t.chat.star}
              disabled={busy || chosen.length === 0}
              onClick={starChosen}
            >
              <Star aria-hidden="true" />
            </button>
            <button
              className="icon-button"
              type="button"
              aria-label={t.chat.forward}
              title={t.chat.forward}
              disabled={chosen.length === 0 || !chosen.every(canForward)}
              onClick={() => setForwarding(chosen.map((item) => item.id))}
            >
              <Forward aria-hidden="true" />
            </button>
          </div>
        )}
        {forwarding && (
          <ForwardWindow
            messages={forwarding}
            onClose={(sent) => {
              setForwarding(null);
              if (sent) {
                endSelect();
                reload();
                onChange();
              }
            }}
          />
        )}
        {props.draftsOn &&
          feed &&
          dialog &&
          !dialog.is_personal &&
          !dialog.is_staff &&
          !selecting && (
            <DraftPanel
              dialogId={dialogId}
              waitingId={feed.items.at(-1)?.direction === "in" ? (feed.items.at(-1)?.id ?? 0) : 0}
              canSend={feed.can_send}
              onUse={write}
              onAttach={(files) =>
                void act(async () => {
                  for (const file of files) {
                    await postJson(`${API}/dialogs/${dialogId}/send-library`, { file_id: file.id });
                  }
                })
              }
            />
          )}
        {/* Лимитов переписки нет (D-062): строка видна, только если первым писать нельзя. */}
        {feed && dialog && feed.can_send && feed.compose.blocked && (
          <p className="chat-opener blocked">{errorText(feed.compose.blocked)}</p>
        )}
        {feed && dialog && feed.can_send && !selecting && (
          <Composer
            dialogId={dialogId}
            text={text}
            setText={write}
            blocked={Boolean(feed.compose.blocked)}
            busy={busy}
            act={act}
            onError={setError}
            reply={
              reply ? { id: reply.id, who: whoOf(reply, dialog), line: quoteLine(reply) } : null
            }
            onCancelReply={() => setReply(null)}
            editing={editing ? { id: editing.id, line: editing.text } : null}
            onCancelEdit={stopEditing}
            canPrice={props.canPrice}
            canPriceList={props.canPriceList}
            mail={dialog?.channel_kind === "email"}
            textOnly={dialog?.channel_kind === "instagram"}
          />
        )}
        {feed && dialog && !feed.can_send && <p className="chat-closed">{props.reason(dialog)}</p>}
      </section>
      {dialog && withProfile && props.profile && (
        <ClientPanel
          key={dialog.client_id ?? 0}
          me={props.me}
          dialog={dialog}
          onClose={() => props.onProfile(false)}
        />
      )}
    </>
  );
}

// «Сообщения»: диалоги номеров, к которым у человека есть доступ, и экран номеров.
const FROM_MENU: ChatStart = { id: null, text: "", kind: "" };
const NO_VIEWS: ViewItem[] = [];
export default function Chat({ me, start = FROM_MENU }: { me: Me; start?: ChatStart }) {
  // Диалоги и номера — переключатель в шапке списка, а не колонка представлений:
  // ширина экрана уходит ленте и карточке клиента (S62).
  // «Номера» открывает и ссылка из другого раздела: консоль, экран дня, кампании (T62).
  const [view, setView] = useState(start.kind === "numbers" ? "numbers" : "dialogs");
  // Место стоит в адресе: обновление страницы и «Назад» возвращают «Номера», а не «Диалоги» (D-201).
  // Список пуст: переключатель раздел рисует сам.
  useViews(NO_VIEWS, view, setView);
  const goView = useContext(GoView);
  const [channels, setChannels] = useState<ChatChannels | null>(null);
  const [dialogs, setDialogs] = useState<ChatDialog[] | null>(null);
  const [waiting, setWaiting] = useState<number | null>(null);
  const tellUnread = useContext(TellUnread);
  const [profile, pickProfile] = useProfile();
  const [channel, setChannel] = useKept("chat.channel", "");
  // Чужое слово в адресе страницы — не вид списка.
  const [kind, setKind] = useKept(
    "chat.kind",
    Object.hasOwn(t.chat.kinds, start.kind) ? start.kind : "",
  );
  const [text, setText] = useKept("chat.text", "");
  const query = useDebounced(text);
  const [size, more] = useSize(`${channel}|${query}|${kind}`);
  const [total, setTotal] = useState(0);
  const [open, setOpen] = useState<number | null>(() => {
    // «Написать» с экрана дня (S35) кладёт текст в поле ответа 1 раз: после отправки он не вернётся.
    if (start.id !== null && start.text) keepDraft(start.id, { text: start.text });
    return start.id ?? seenValue("chat.open", null);
  });
  useSeen("chat.open", open);
  const [error, setError] = useState("");
  const [turn, setTurn] = useState(0);
  const reload = useCallback(() => setTurn((value) => value + 1), []);
  const retry = () => {
    setError("");
    reload();
  };
  // На телефоне диалог и карточка клиента закрывают список: «Назад» снимает их по 1 (D-201).
  const phone = usePhone();
  const alone = phone && view === "dialogs" && open !== null;
  useLayer(alone, () => setOpen(null));
  useLayer(alone && profile, () => pickProfile(false));

  useEffect(() => {
    let active = true;
    const load = () => getJson<ChatChannels>(`${API}/channels`);
    load()
      .then((data) => active && setChannels(data))
      .catch((problem) => active && setError(problemText(problem)));
    // Вкладку держат открытой весь день: номер теряет связь и возвращается без её обновления (T62).
    const timer = window.setInterval(() => {
      load()
        .then((data) => active && setChannels(data))
        .catch(() => undefined); // об ошибке связи скажет список диалогов
    }, CHANNELS_EVERY);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [turn, view]);

  useEffect(() => {
    let active = true;
    const load = () =>
      getJson<{ items: ChatDialog[]; total: number; waiting: number }>(`${API}/dialogs`, {
        channel_id: channel,
        q: query,
        kind,
        limit: size,
      })
        .then((data) => {
          if (active) {
            setDialogs(data.items);
            setTotal(data.total);
            setWaiting(data.waiting);
            tellUnread(data.waiting);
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
  }, [channel, query, kind, size, turn, tellUnread]);

  // Черновики агента включает владелец платформы в консоли. «Чаты» открыты весь день, поэтому
  // экран узнаёт об этом сам, а не после обновления страницы (T62, круг 123).
  const [draftsOn, setDraftsOn] = useState(false);
  useEffect(() => {
    let active = true;
    const load = () =>
      getJson<AgentPolicy>("/api/v1/agent/policy")
        .then((policy) => active && setDraftsOn(policy.drafts_on))
        .catch(() => undefined); // нет связи — стоит прежнее, об ошибке скажет список диалогов
    void load();
    const timer = window.setInterval(() => void load(), CHANNELS_EVERY);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const canConnect = me.actions.includes("chat.numbers");
  // Почему из системы нельзя ответить: личный диалог, режим чтения или номер не подключён.
  const reason = useCallback(
    (dialog: ChatDialog) => {
      if (dialog.is_personal) return t.errors.personal_dialog;
      const number = channels?.items.find((item) => item.id === dialog.channel_id);
      if (number && number.mode !== "send") return t.errors.mirror_mode;
      if (!canConnect) return t.errors.channel_offline;
      return (
        <>
          {t.chat.offline}{" "}
          <button className="link" type="button" onClick={() => goView("numbers")}>
            {t.chat.toNumbers}
          </button>
        </>
      );
    },
    [channels, canConnect, goView],
  );

  // Открытый диалог виден в списке: из «Моего дня» и из карточки открывают и старые (T62).
  const rows = useCurrentInView<HTMLUListElement>(`${open} ${Boolean(dialogs?.length)}`);
  const noNumbers = channels?.items.length === 0;
  const head = (
    <header className="inbox-head">
      <PageTitle />
      <span className="switch small" role="group" aria-label={t.shell.views}>
        <button type="button" aria-pressed={view === "dialogs"} onClick={() => goView("dialogs")}>
          {t.chat.dialogs}
          {Boolean(waiting) && (
            <i className="num switch-count" aria-label={t.chat.unreadDialogs(waiting ?? 0)}>
              {waiting}
            </i>
          )}
        </button>
        <button type="button" aria-pressed={view === "numbers"} onClick={() => goView("numbers")}>
          {t.chat.numbers}
        </button>
      </span>
    </header>
  );

  return (
    <>
      {view === "numbers" && (
        <div className="inbox-numbers">
          {head}
          <Numbers me={me} data={channels} onChange={reload} />
        </div>
      )}
      {view === "dialogs" && (
        <div
          className={[
            "chat",
            open === null ? "" : "opened",
            open !== null && profile ? "with-profile" : "",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          <section className="chat-list" aria-label={t.chat.dialogs}>
            {head}
            {/* Номеров и диалогов нет: искать и отбирать нечего (T62, круг 73). */}
            {!(noNumbers && dialogs?.length === 0 && !query && !channel && !kind) && (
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
                  {/* Номер отбора закрыли: список пуст, а отбор показывал «Все номера» (T62). */}
                  {channels && (
                    <KeptOption value={Number(channel) || null} among={channels.items} />
                  )}
                  {(channels?.items ?? []).map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.title}
                    </option>
                  ))}
                </select>
                <select
                  value={kind}
                  aria-label={t.chat.kindLabel}
                  onChange={(event) => setKind(event.target.value)}
                >
                  {Object.entries(t.chat.kinds).map(([code, label]) => (
                    <option key={code} value={code}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
            )}
            {!me.viewed && !noNumbers && <AlertsHint who={me.id} />}
            {error && <ErrorLine text={error} onRetry={retry} />}
            {/* Тихий список читался как «никто не пишет», а у номера не было связи (T62). */}
            {channels?.items.map(
              (item) =>
                item.lost_at && (
                  <p key={item.id} className="alert-line num" role="status">
                    {t.chat.lost(item.title, item.kind, formatMoment(item.lost_at), canConnect)}
                  </p>
                ),
            )}
            {!dialogs && !error && <p className="muted loading">{t.loading}</p>}
            {dialogs && dialogs.length === 0 && (
              <Empty
                {...(noNumbers
                  ? noNumbersText(canConnect)
                  : whyEmpty(kind, Boolean(query || channel)))}
              >
                {noNumbers && canConnect && (
                  <button className="ghost" type="button" onClick={() => goView("numbers")}>
                    {t.chat.toNumbers}
                  </button>
                )}
              </Empty>
            )}
            {/* Пустой список рисовал линию под сообщением «Номеров нет». */}
            {dialogs && dialogs.length > 0 && (
              <ul className="chat-rows" ref={rows}>
                {dialogs.map((dialog) => (
                  <li key={dialog.id}>
                    <button
                      type="button"
                      className="chat-row"
                      aria-current={open === dialog.id}
                      onClick={() => setOpen(dialog.id)}
                    >
                      <b>{dialogName(dialog)}</b>
                      <small className="num">{formatShort(dialog.last_at)}</small>
                      <span>
                        {dialog.is_personal
                          ? t.chat.personal
                          : open !== dialog.id && draftText(dialog.id)
                            ? t.chat.unfinished(draftText(dialog.id))
                            : lastLine(dialog.last_text, dialog.last_kind)}
                      </span>
                      {dialog.unread > 0 && (
                        <i className="num" aria-label={t.chat.unread(dialog.unread)}>
                          {dialog.unread}
                        </i>
                      )}
                      <small>
                        {dialog.stuck && (
                          <em className="row-lead stuck">{t.chatStatus[dialog.stuck]}</em>
                        )}
                        {dialog.lead && <em className="row-lead">{t.chat.lead}</em>}
                        <span
                          className={`cat-dot ${labelClass(dialogLabel(channels?.items ?? [], dialog.channel_id))}`}
                          title={labelTitle(
                            dialogLabel(channels?.items ?? [], dialog.channel_id),
                            dialog.channel,
                          )}
                          aria-hidden="true"
                        />
                        {[
                          ...freshFacts(dialogName(dialog), [dialog.client, dialog.contact ?? ""]),
                          dialog.channel,
                        ]
                          .map(nameText)
                          .join(DOT)}
                      </small>
                    </button>
                  </li>
                ))}
                {dialogs.length < total && (
                  <li className="chat-rest">
                    <ListMore
                      {...{ total, size, error }}
                      shown={dialogs.length}
                      onMore={more}
                      onRetry={retry}
                    />
                  </li>
                )}
              </ul>
            )}
          </section>
          {open === null ? (
            <p className="chat-feed chat-empty muted">{chooseHint(dialogs)}</p>
          ) : (
            <Feed
              key={open}
              me={me}
              dialogId={open}
              row={dialogs?.find((dialog) => dialog.id === open)}
              canProfile={me.menu.includes("clients")}
              profile={profile}
              onProfile={pickProfile}
              draftsOn={draftsOn}
              canLiftStop={me.actions.includes("chat.numbers")}
              canNote={me.actions.includes("clients.edit")}
              canPrice={me.menu.includes("products")}
              canPriceList={me.menu.includes("prices") && me.actions.includes("prices.send")}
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
