import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  AtSign,
  CircleHelp,
  Mail,
  Pause,
  Pencil,
  Play,
  Plug,
  Plus,
  QrCode,
  RefreshCw,
  Unplug,
} from "lucide-react";
import { askFirst } from "../ask";
import { postJson } from "../api";
import type { Me } from "../api";
import { DOT, clockOptions, formatCount, formatMoment, formatPhone } from "../format";
import { problemText } from "../hooks";
import { labelClass, labelTitle } from "../labels";
import { noNumbersText } from "../messages";
import { t } from "../strings";
import { onlyChanged, same } from "../typed";
import type { ChatChannel, ChatChannels, ChatPerson } from "../types";
import { ActionMenu, Empty, ErrorLine, FaultLine, HeadAction, Modal, TextField } from "../ui";
import type { Fault } from "../ui";
import { useStudies } from "../study";
import StudyLine from "./StudyLine";
import InstagramHelp from "./InstagramHelp";

const API = "/api/v1/chat/channels";
// QR-код живёт 20–60 секунд: окно просит новую картинку и состояние номера через эти паузы.
const QR_EVERY = 8000;
const STATE_EVERY = 4000;

function QrWindow({ channel, onClose }: { channel: ChatChannel; onClose: () => void }) {
  const [tick, setTick] = useState(0);
  const [ready, setReady] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const check = () =>
      postJson<ChatChannel>(`${API}/${channel.id}/refresh`)
        .then((now) => {
          if (!active) return;
          setError("");
          if (now.state === "working") setDone(true);
        })
        .catch((problem) => active && setError(problemText(problem)));
    const first = window.setInterval(() => setTick((value) => value + 1), QR_EVERY);
    const second = window.setInterval(() => void check(), STATE_EVERY);
    return () => {
      active = false;
      window.clearInterval(first);
      window.clearInterval(second);
    };
  }, [channel.id]);

  return (
    <Modal title={t.chat.qrTitle(channel.title)} sticky onClose={onClose}>
      <div className="qr-box">
        {done ? (
          <p className="qr-done">{t.chat.qrDone}</p>
        ) : (
          <>
            <ol className="qr-steps">
              {t.chat.qrSteps.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
            {/* Картинку отдаёт сервер. Новый адрес каждые 8 секунд: QR-код живёт недолго. */}
            <img
              src={`${API}/${channel.id}/qr?t=${tick}`}
              alt={t.chat.qrAlt}
              hidden={!ready}
              onLoad={() => setReady(true)}
              onError={() => setReady(false)}
            />
            {!ready && <p className="muted">{t.chat.qrWait}</p>}
          </>
        )}
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="button" onClick={onClose}>
            {done ? t.chat.done : t.close}
          </button>
        </div>
      </div>
    </Modal>
  );
}

// Сотрудника отключили или сменили ему роль: диалоги номера он больше не ведёт.
const memberName = (person: ChatPerson) =>
  person.works === false ? t.chat.memberOff(person.name) : person.name;

function NumberForm(props: {
  channel: ChatChannel | null;
  // Новый канал: номер WhatsApp или почтовый ящик (S25).
  kind: string;
  data: ChatChannels;
  canMode: boolean;
  canLimit: boolean;
  onClose: (saved: boolean) => void;
}) {
  const { channel, data } = props;
  const [title, setTitle] = useState(channel?.title ?? "");
  // Отключённого в списке сотрудников нет: отметка оставалась невидимой, и сервер отказывал
  // в любой правке номера (T62, круг 59). Запись убирает его, строка ниже это говорит.
  const gone = (channel?.members ?? []).filter((person) => person.works === false);
  const isGone = (id: number) => gone.some((person) => person.id === id);
  const [owner, setOwner] = useState(
    channel?.owner_id && !isGone(channel.owner_id) ? String(channel.owner_id) : "",
  );
  const [members, setMembers] = useState<number[]>(
    (channel?.members ?? []).map((person) => person.id).filter((id) => !isGone(id)),
  );
  // Отключённого форма убрала сама: это не правка человека, вопроса о нём нет.
  const [queue] = useState(members);
  const [rule, setRule] = useState(channel?.lead_rule ?? "");
  const [mode, setMode] = useState(channel?.mode ?? "mirror");
  const [gap, setGap] = useState(String(channel?.gap_seconds ?? 15));
  const [typing, setTyping] = useState(channel?.typing_on ?? true);
  const [speed, setSpeed] = useState(String(channel?.typing_cps ?? 5));
  const [typingMax, setTypingMax] = useState(String(channel?.typing_max ?? 25));
  const [limit, setLimit] = useState(String(channel?.mailing_new_limit ?? 20));
  const [known, setKnown] = useState(String(channel?.mailing_known_limit ?? 50));
  const [pauseFrom, setPauseFrom] = useState(String(channel?.mailing_pause_from ?? 2));
  const [pauseTo, setPauseTo] = useState(String(channel?.mailing_pause_to ?? 5));
  const [hoursFrom, setHoursFrom] = useState(channel?.hours_from ?? "10:00");
  const [hoursTo, setHoursTo] = useState(channel?.hours_to ?? "18:00");
  const [days, setDays] = useState(channel?.send_days ?? "12345");
  const kind = channel?.kind ?? props.kind;
  const mailbox = kind === "email";
  // Instagram (S71): название, сотрудники и правило лидов. Токен — в «Ключах и токенах».
  const instagram = kind === "instagram";
  const [address, setAddress] = useState(channel?.mail_address ?? "");
  const [imapHost, setImapHost] = useState(channel?.imap_host ?? "");
  const [imapPort, setImapPort] = useState(String(channel?.imap_port ?? 993));
  const [smtpHost, setSmtpHost] = useState(channel?.smtp_host ?? "");
  const [smtpPort, setSmtpPort] = useState(String(channel?.smtp_port ?? 465));
  const [login, setLogin] = useState(channel?.mail_login ?? "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  function form(): Record<string, unknown> {
    const body: Record<string, unknown> = {
      title,
      owner_id: owner ? Number(owner) : null,
      member_ids: members,
    };
    if (rule) body.lead_rule = rule;
    if (channel && props.canMode && mode !== channel.mode) body.mode = mode;
    if (mailbox) {
      if (!channel) body.kind = "email";
      Object.assign(body, {
        mail_address: address,
        imap_host: imapHost,
        imap_port: Number(imapPort) || 0,
        smtp_host: smtpHost,
        smtp_port: Number(smtpPort) || 0,
        mail_login: login || address,
      });
      // Пустое поле пароля не меняет пароль: сервер его не отдаёт.
      if (password) body.mail_password = password;
    } else if (instagram) {
      if (!channel) body.kind = "instagram";
    } else if (channel) {
      body.gap_seconds = Number(gap) || 0;
      body.typing_on = typing;
      body.typing_cps = Number(speed) || 0;
      body.typing_max = Number(typingMax) || 0;
    }
    // Ящик тоже делает рассылку (S75): у него те же лимиты, пауза, часы и дни.
    if (channel && !instagram) {
      body.mailing_new_limit = Number(limit) || 0;
      body.mailing_known_limit = Number(known) || 0;
      body.mailing_pause_from = Number(pauseFrom) || 0;
      body.mailing_pause_to = Number(pauseTo) || 0;
      body.hours_from = hoursFrom;
      body.hours_to = hoursTo;
      body.send_days = days;
    }
    return body;
  }
  // Сотрудников и ответственного сверяем с записью номера, а не с формой: отключённых форма уже
  // убрала, и это тоже правка.
  const [opened] = useState(() => ({
    ...form(),
    owner_id: channel?.owner_id ?? null,
    member_ids: (channel?.members ?? []).map((person) => person.id),
  }));

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    const body = form();
    try {
      const changed = onlyChanged(body, opened);
      // Кого видела форма: сотрудника, которого за это время добавил коллега, запись не уберёт.
      if (changed.member_ids) changed.members_was = opened.member_ids;
      if (channel) await postJson(`${API}/${channel.id}`, changed);
      else await postJson(API, body);
      props.onClose(true);
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  function toggle(id: number) {
    setMembers((rows) => (rows.includes(id) ? rows.filter((item) => item !== id) : [...rows, id]));
  }

  function toggleDay(day: string) {
    setDays((value) => (value.includes(day) ? value.replace(day, "") : value + day));
  }

  // Лимит рассылки на новые номера выше 20 ставит владелец платформы. Лимит номера уже выше 20 —
  // поле его показывает.
  const limitTop = props.canLimit ? 30 : Math.max(20, channel?.mailing_new_limit ?? 20);

  return (
    <Modal
      title={
        mailbox
          ? channel
            ? t.chat.editMailbox
            : t.chat.addMailbox
          : instagram
            ? channel
              ? t.chat.editInstagram
              : t.chat.addInstagram
            : channel
              ? t.chat.editNumber
              : t.chat.addNumber
      }
      sticky
      onClose={() => props.onClose(false)}
      unsaved={!same(members, queue)}
    >
      <form className="form card-form" onSubmit={save}>
        <TextField
          label={
            mailbox ? t.chat.mailboxTitle : instagram ? t.chat.instagramTitle : t.chat.numberTitle
          }
          value={title}
          onChange={setTitle}
          required
        />
        <p className="form-hint">
          {mailbox ? t.chat.mailboxHint : instagram ? t.chat.instagramHint : t.chat.numberHint}
        </p>
        {mailbox && (
          <fieldset className="checks">
            <legend>{t.chat.mailServers}</legend>
            <p className="form-hint">{t.chat.mailServersHint}</p>
            <TextField
              label={t.chat.mailAddress}
              type="email"
              value={address}
              onChange={setAddress}
              required
            />
            <div className="pair">
              <TextField label={t.chat.imapHost} value={imapHost} onChange={setImapHost} required />
              <label className="field">
                {t.chat.imapPort}
                <input
                  type="number"
                  min={1}
                  max={65535}
                  required
                  value={imapPort}
                  onChange={(event) => setImapPort(event.target.value)}
                />
              </label>
            </div>
            <div className="pair">
              <TextField label={t.chat.smtpHost} value={smtpHost} onChange={setSmtpHost} required />
              <label className="field">
                {t.chat.smtpPort}
                <input
                  type="number"
                  min={1}
                  max={65535}
                  required
                  value={smtpPort}
                  onChange={(event) => setSmtpPort(event.target.value)}
                />
              </label>
            </div>
            <label className="field">
              {t.chat.mailLogin}
              <input
                autoComplete="off"
                value={login}
                placeholder={address}
                onChange={(event) => setLogin(event.target.value)}
              />
              <small className="form-hint">{t.chat.mailLoginHint}</small>
            </label>
            <label className="field">
              {t.chat.mailPassword}
              <input
                type="password"
                autoComplete="new-password"
                value={password}
                required={!channel?.mail_password_set}
                onChange={(event) => setPassword(event.target.value)}
              />
              <small className="form-hint">
                {channel?.mail_password_set ? t.chat.mailPasswordSet : t.chat.mailPasswordHint}
              </small>
            </label>
          </fieldset>
        )}
        <fieldset className="checks">
          <legend>
            {mailbox ? t.chat.mailMembers : instagram ? t.chat.instagramMembers : t.chat.members}
          </legend>
          <p className="form-hint">
            {mailbox
              ? t.chat.mailMembersHint
              : instagram
                ? t.chat.instagramMembersHint
                : t.chat.membersHint}
          </p>
          {data.people.map((person) => (
            <label key={person.id}>
              <input
                type="checkbox"
                checked={members.includes(person.id) || String(person.id) === owner}
                disabled={String(person.id) === owner}
                onChange={() => toggle(person.id)}
              />
              {person.name}
              <small>{t.roles[person.role] ?? person.role}</small>
            </label>
          ))}
          {gone.length > 0 && (
            <p className="form-hint">{t.chat.goneHint(gone.map((person) => person.name))}</p>
          )}
        </fieldset>
        <div className="pair">
          <label className="field">
            {mailbox ? t.chat.mailOwner : instagram ? t.chat.instagramOwner : t.chat.owner}
            <select value={owner} onChange={(event) => setOwner(event.target.value)}>
              <option value="">{t.chat.noOwner}</option>
              {data.people.map((person) => (
                <option key={person.id} value={person.id}>
                  {person.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            {t.chat.rule}
            <select value={rule} onChange={(event) => setRule(event.target.value)}>
              {!channel && <option value="" />}
              {data.rules.map((code) => (
                <option key={code} value={code}>
                  {(mailbox || instagram ? t.mailRules : t.chatRules)[code] ?? code}
                </option>
              ))}
            </select>
            {rule === "manual" && <small className="form-hint">{t.chat.ruleManual}</small>}
          </label>
        </div>
        {channel && props.canMode && (
          <label className="field">
            {t.chat.mode}
            <select value={mode} onChange={(event) => setMode(event.target.value)}>
              {Object.entries(t.chatModes).map(([code, label]) => (
                <option key={code} value={code}>
                  {label}
                </option>
              ))}
            </select>
            <small className="form-hint">{t.chat.modeHint}</small>
          </label>
        )}
        {channel && !mailbox && !instagram && (
          <fieldset className="checks">
            <legend>{t.chat.tempo}</legend>
            <p className="form-hint">{t.chat.tempoHint}</p>
            <label className="field">
              {t.chat.gap}
              <input
                type="number"
                min={5}
                max={600}
                required
                value={gap}
                onChange={(event) => setGap(event.target.value)}
              />
            </label>
            <label>
              <input
                type="checkbox"
                checked={typing}
                onChange={(event) => setTyping(event.target.checked)}
              />
              {t.chat.typing}
            </label>
            {typing && (
              <div className="pair">
                <label className="field">
                  {t.chat.typingSpeed}
                  <input
                    type="number"
                    min={2}
                    max={20}
                    required
                    value={speed}
                    onChange={(event) => setSpeed(event.target.value)}
                  />
                </label>
                <label className="field">
                  {t.chat.typingMax}
                  <input
                    type="number"
                    min={0}
                    max={25}
                    required
                    value={typingMax}
                    onChange={(event) => setTypingMax(event.target.value)}
                  />
                </label>
              </div>
            )}
          </fieldset>
        )}
        {channel && !instagram && (
          <fieldset className="checks">
            <legend>{t.chat.mailing}</legend>
            <p className="form-hint">{t.chat.mailingHint}</p>
            <div className="pair">
              <label className="field">
                {mailbox ? t.chat.mailingNewMail : t.chat.mailingNew}
                <input
                  type="number"
                  min={1}
                  max={limitTop}
                  required
                  value={limit}
                  onChange={(event) => setLimit(event.target.value)}
                />
                <small className="form-hint">{t.chat.mailingNewHint(limitTop)}</small>
              </label>
              <label className="field">
                {mailbox ? t.chat.mailingKnownMail : t.chat.mailingKnown}
                <input
                  type="number"
                  min={1}
                  max={500}
                  required
                  value={known}
                  onChange={(event) => setKnown(event.target.value)}
                />
                <small className="form-hint">{t.chat.mailingKnownHint}</small>
              </label>
            </div>
            <div className="pair">
              <label className="field">
                {t.chat.pauseFrom}
                <input
                  type="number"
                  min={1}
                  max={60}
                  required
                  value={pauseFrom}
                  onChange={(event) => setPauseFrom(event.target.value)}
                />
              </label>
              <label className="field">
                {t.chat.pauseTo}
                <input
                  type="number"
                  min={1}
                  max={60}
                  required
                  value={pauseTo}
                  onChange={(event) => setPauseTo(event.target.value)}
                />
              </label>
            </div>
            <div className="pair">
              <label className="field">
                {t.chat.hoursFrom}
                <select value={hoursFrom} onChange={(event) => setHoursFrom(event.target.value)}>
                  {clockOptions(hoursFrom).map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                </select>
              </label>
              <label className="field">
                {t.chat.hoursTo}
                <select value={hoursTo} onChange={(event) => setHoursTo(event.target.value)}>
                  {clockOptions(hoursTo).map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                </select>
              </label>
            </div>
            <fieldset className="checks">
              <legend>{t.chat.sendDays}</legend>
              <div className="week">
                {t.chat.weekDays.map((name, index) => (
                  <label key={name}>
                    <input
                      type="checkbox"
                      checked={days.includes(String(index + 1))}
                      onChange={() => toggleDay(String(index + 1))}
                    />
                    {name}
                  </label>
                ))}
              </div>
            </fieldset>
          </fieldset>
        )}
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy}>
            {busy ? t.saving : t.chat.save}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// «Номера»: РОП подключает номер по QR-коду и ставит на него сотрудников.
// Пауза вручную: руководитель называет причину. Причины системы человек не ставит.
function PauseWindow(props: { channel: ChatChannel; onClose: (saved: boolean) => void }) {
  const [reason, setReason] = useState("complaint");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await postJson(`${API}/${props.channel.id}/pause`, { paused: true, reason });
      props.onClose(true);
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal title={t.chat.pauseTitle} onClose={() => props.onClose(false)}>
      <form className="form card-form" onSubmit={save}>
        <p className="form-hint">{t.chat.pauseHint}</p>
        <label className="field">
          {t.chat.pauseReason}
          <select value={reason} onChange={(event) => setReason(event.target.value)}>
            <option value="complaint">{t.chatPauses.complaint}</option>
            <option value="manual">{t.chatPauses.manual}</option>
          </select>
        </label>
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy}>
            {busy ? t.saving : t.chat.pauseSet}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// Ход загрузки истории чатов номера: полоса до конца загрузки, потом итог.
function History({ channel }: { channel: ChatChannel }) {
  if (channel.history_progress === null) return null;
  const count = formatCount(channel.history_count);
  if (channel.history_done_at)
    return (
      <p className="muted num">
        {t.chat.historyDone(count, formatMoment(channel.history_done_at))}
      </p>
    );
  return (
    <div className="history-bar">
      <p className="muted num">{t.chat.historyLoading(channel.history_progress, count)}</p>
      <progress max={100} value={channel.history_progress} aria-label={t.chat.historyLabel} />
    </div>
  );
}

// Пока идёт загрузка истории, список номеров читается заново раз в 5 секунд.
const HISTORY_POLL_MS = 5000;

// «Мой день» зовёт сюда из-за номера без связи: он стоит первым, а не там, куда его поставил алфавит.
const lostFirst = (rows: ChatChannel[]) =>
  [...rows].sort((a, b) => Number(Boolean(b.lost_at)) - Number(Boolean(a.lost_at)));

export default function Numbers(props: {
  me: Me;
  data: ChatChannels | null;
  onChange: () => void;
}) {
  const { data, onChange } = props;
  const canManage = props.me.actions.includes("chat.numbers");
  // Новый канал: «whatsapp», «email» или «instagram». Правка: сам канал.
  const [editing, setEditing] = useState<ChatChannel | "whatsapp" | "email" | "instagram" | null>(
    null,
  );
  const [help, setHelp] = useState(false);
  const [qr, setQr] = useState<ChatChannel | null>(null);
  const [pausing, setPausing] = useState<ChatChannel | null>(null);
  const canResume = props.me.actions.includes("chat.resume");
  const studies = useStudies(props.me, data);
  // Номер, чьё действие не прошло: карточек много, строка над ними уходила за край экрана.
  const [fault, setFault] = useState<Fault>(null);
  const [busy, setBusy] = useState(false);
  const loading = Boolean(
    data?.items.some((row) => row.history_progress !== null && !row.history_done_at),
  );

  useEffect(() => {
    if (!loading) return;
    const timer = window.setInterval(onChange, HISTORY_POLL_MS);
    return () => window.clearInterval(timer);
  }, [loading, onChange]);

  async function act(channel: ChatChannel, run: () => Promise<unknown>) {
    setBusy(true);
    setFault(null);
    try {
      await run();
      onChange();
    } catch (problem) {
      setFault({ at: String(channel.id), text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  function connect(channel: ChatChannel) {
    void act(channel, async () => {
      await postJson(`${API}/${channel.id}/connect`);
      // Ящик и Instagram подключаются сразу: QR-кода у них нет. Ошибку покажет карточка.
      if (channel.kind === "whatsapp") setQr(channel);
    });
  }

  async function logout(channel: ChatChannel) {
    const ask = {
      email: t.chat.mailLogoutAsk,
      instagram: t.chat.instagramLogoutAsk,
    }[channel.kind];
    if (!(await askFirst(ask ?? t.chat.logoutAsk))) return;
    void act(channel, () => postJson(`${API}/${channel.id}/logout`));
  }

  async function resume(channel: ChatChannel) {
    if (!(await askFirst(t.chat.pauseLiftAsk))) return;
    void act(channel, () => postJson(`${API}/${channel.id}/pause`, { paused: false }));
  }

  if (!data) return <p className="muted loading">{t.loading}</p>;
  return (
    <>
      {canManage && (
        <HeadAction>
          <ActionMenu
            items={[
              { label: t.chat.addMailbox, icon: Mail, onPick: () => setEditing("email") },
              { label: t.chat.addInstagram, icon: AtSign, onPick: () => setEditing("instagram") },
              { label: t.chat.instagramHelp.open, icon: CircleHelp, onPick: () => setHelp(true) },
            ]}
          />
          <button className="primary compact" type="button" onClick={() => setEditing("whatsapp")}>
            <Plus aria-hidden="true" />
            {t.chat.addNumber}
          </button>
        </HeadAction>
      )}
      {data.items.length === 0 && <Empty {...noNumbersText(canManage)} />}
      <ul className="numbers">
        {lostFirst(data.items).map((channel) => {
          const owner = channel.members.find((person) => person.id === channel.owner_id);
          const mailbox = channel.kind === "email";
          const instagram = channel.kind === "instagram";
          const messenger = channel.kind === "whatsapp";
          const rule =
            (messenger ? t.chatRules : t.mailRules)[channel.lead_rule] ?? channel.lead_rule;
          const address = mailbox
            ? channel.mail_address
            : instagram
              ? channel.ig_username && `@${channel.ig_username}`
              : formatPhone(channel.phone);
          return (
            <li key={channel.id} className="number-card">
              <header>
                <span
                  className={`cat-dot ${labelClass(channel.label)}`}
                  title={labelTitle(channel.label, channel.title)}
                  aria-hidden="true"
                />
                <b>{channel.title}</b>
                <span className={`badge state-${channel.state}`}>
                  {t.chatStates[channel.state] ?? channel.state}
                </span>
                {channel.paused && <span className="badge state-failed">{t.chat.pauseBadge}</span>}
              </header>
              {channel.paused && (
                <p className="pause-note" role="status">
                  {t.chat.pauseNote(t.chatPauses[channel.pause_reason] ?? channel.pause_reason)}
                </p>
              )}
              <p className="num">
                {[t.chatKinds[channel.kind], address].filter(Boolean).join(DOT)}
              </p>
              {channel.lost_at && (
                <p className="pause-note num" role="status">
                  {t.chat.lostNote(formatMoment(channel.lost_at))}
                </p>
              )}
              {channel.link_error && (
                <p className="pause-note" role="status">
                  {t.errors[channel.link_error] ?? channel.link_error}
                </p>
              )}
              <dl>
                <dt>
                  {mailbox
                    ? t.chat.mailMembers
                    : instagram
                      ? t.chat.instagramMembers
                      : t.chat.members}
                </dt>
                <dd>{channel.members.map(memberName).join(", ") || t.chat.nobody}</dd>
                <dt>{t.chat.rule}</dt>
                <dd>{owner && channel.lead_rule === "owner" ? memberName(owner) : rule}</dd>
                <dt>{t.chat.mode}</dt>
                <dd>{t.chatModes[channel.mode] ?? channel.mode}</dd>
              </dl>
              <p className="muted num">{t.chat.dialogsCount(channel.dialogs)}</p>
              {(messenger || mailbox) && (
                <p className="muted num">
                  {t.chat.firstLine(channel.first_today, channel.first_week)}
                </p>
              )}
              {!messenger && (
                <p className="muted">{mailbox ? t.chat.mailRead : t.chat.instagramRead}</p>
              )}
              {(messenger || mailbox) && (
                <p className="muted num">
                  {(mailbox ? t.chat.mailingLineMail : t.chat.mailingLine)(
                    channel.mailing_new_limit,
                    channel.mailing_known_limit,
                  )}
                </p>
              )}
              <History channel={channel} />
              <StudyLine study={studies[channel.id]} />
              <FaultLine fault={fault} at={String(channel.id)} />
              {canManage && (
                <div className="actions">
                  {channel.state !== "working" && (
                    <button
                      className="primary compact"
                      type="button"
                      disabled={busy}
                      onClick={() => connect(channel)}
                    >
                      {messenger ? <QrCode aria-hidden="true" /> : <Plug aria-hidden="true" />}
                      {messenger ? t.chat.connect : t.chat.mailConnect}
                    </button>
                  )}
                  {messenger && (
                    <button
                      className="ghost compact"
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void act(channel, () => postJson(`${API}/${channel.id}/refresh`))
                      }
                    >
                      <RefreshCw aria-hidden="true" />
                      {t.chat.check}
                    </button>
                  )}
                  <button
                    className="ghost compact"
                    type="button"
                    onClick={() => setEditing(channel)}
                  >
                    <Pencil aria-hidden="true" />
                    {t.chat.edit}
                  </button>
                  {channel.state === "working" && (
                    <button
                      className="ghost compact"
                      type="button"
                      disabled={busy}
                      onClick={() => logout(channel)}
                    >
                      <Unplug aria-hidden="true" />
                      {mailbox
                        ? t.chat.mailLogout
                        : instagram
                          ? t.chat.instagramLogout
                          : t.chat.logout}
                    </button>
                  )}
                  {!channel.paused && messenger && (
                    <button
                      className="ghost compact"
                      type="button"
                      disabled={busy}
                      onClick={() => setPausing(channel)}
                    >
                      <Pause aria-hidden="true" />
                      {t.chat.pauseSet}
                    </button>
                  )}
                  {channel.paused && canResume && (
                    <button
                      className="ghost compact"
                      type="button"
                      disabled={busy}
                      onClick={() => resume(channel)}
                    >
                      <Play aria-hidden="true" />
                      {t.chat.pauseLift}
                    </button>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {canManage && <p className="muted">{t.chat.gateway}</p>}
      {editing !== null && (
        <NumberForm
          channel={typeof editing === "string" ? null : editing}
          kind={typeof editing === "string" ? editing : editing.kind}
          data={data}
          canMode={props.me.actions.includes("chat.mode")}
          canLimit={props.me.actions.includes("chat.limit")}
          onClose={(saved) => {
            setEditing(null);
            if (saved) onChange();
          }}
        />
      )}
      {help && (
        <InstagramHelp
          onClose={() => setHelp(false)}
          onAdd={() => {
            setHelp(false);
            setEditing("instagram");
          }}
        />
      )}
      {pausing && (
        <PauseWindow
          channel={pausing}
          onClose={(saved) => {
            setPausing(null);
            if (saved) onChange();
          }}
        />
      )}
      {qr && (
        <QrWindow
          channel={qr}
          onClose={() => {
            setQr(null);
            onChange();
          }}
        />
      )}
    </>
  );
}
