import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { postJson } from "../api";
import type { Me } from "../api";
import { DOT, fullName } from "../format";
import { problemText } from "../hooks";
import { t } from "../strings";
import { setThemeMode, themeMode, themeModes } from "../themeMode";
import type { ThemeMode } from "../themeMode";
import { Modal, NoteLine, PasswordField, TextField } from "../ui";
import type { Note } from "../ui";
import { CodeSetup } from "./SecondFactor";
import { Sessions } from "./Sessions";
import { ViewsPart } from "./Views";
import AlertsPart from "./AlertsPart";
import { TelegramPart } from "./TelegramParts";

// Профиль: человек меняет свой пароль и свою почту. Оба действия требуют текущий пароль.
// Второй фактор в профиле: включить код, выключить его (если роль позволяет).
function SecondFactorPart(props: { me: Me; onMe: (me: Me) => void }) {
  const f = t.secondFactor;
  const [password, setPassword] = useState("");
  const [note, setNote] = useState<Note>(null);
  const [busy, setBusy] = useState(false);
  const required = props.me.second_factor_required;

  async function turnOff(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNote(null);
    try {
      props.onMe(await postJson<Me>("/api/v1/account/totp/off", { password }));
      setPassword("");
    } catch (problem) {
      setNote({ ok: false, text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="form">
      <h3>{f.title}</h3>
      {!props.me.second_factor && (
        <>
          <p className="form-hint">{f.off}</p>
          <CodeSetup onDone={props.onMe} />
        </>
      )}
      {props.me.second_factor && (
        <>
          <p className="ok-line">{f.on}</p>
          {required ? (
            <p className="form-hint">{f.required}</p>
          ) : (
            <form className="form" onSubmit={turnOff}>
              <PasswordField
                label={f.password}
                autoComplete="current-password"
                value={password}
                onChange={setPassword}
              />
              <button className="ghost compact" type="submit" disabled={busy}>
                {f.disable}
              </button>
            </form>
          )}
          <p className="form-hint">
            {props.me.role === "platform_owner" ? f.lostPhoneOwner : f.lostPhone}
          </p>
        </>
      )}
      <NoteLine note={note} />
    </section>
  );
}

// Тема экрана (D-176): «Системная», «Светлая» или «Тёмная». Выбор живёт на устройстве.
function ThemePart() {
  const [mode, setMode] = useState<ThemeMode>(themeMode);

  function choose(next: ThemeMode) {
    setThemeMode(next);
    setMode(next);
  }

  return (
    <section className="form">
      <h3>{t.profile.themeTitle}</h3>
      <span className="switch theme-switch" role="group" aria-label={t.profile.themeTitle}>
        {themeModes.map((code) => (
          <button
            key={code}
            type="button"
            aria-pressed={mode === code}
            onClick={() => choose(code)}
          >
            {t.profile.themes[code]}
          </button>
        ))}
      </span>
      <p className="form-hint">{t.profile.themeHint}</p>
    </section>
  );
}

// Имя и роль сотрудника меняют эти роли, в «Доступах». РОП видит раздел, но не правит (D-172).
const KEEPERS = ["director", "platform_owner"];

// Редкое дело: форма закрыта, пока её не открыли. 2 формы с 5 полями стояли первыми и отодвигали
// «Второй фактор» и «Где вы вошли» за край экрана телефона (T62, круг 79).
function Fold({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="fold">
      <summary>{title}</summary>
      {children}
    </details>
  );
}

export default function Profile(props: {
  me: Me;
  onClose: () => void;
  onEmail: (email: string) => void;
  onMe: (me: Me) => void;
  onGuide: () => void;
}) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [passwordNote, setPasswordNote] = useState<Note>(null);
  const [email, setEmail] = useState("");
  const [confirm, setConfirm] = useState("");
  const [emailNote, setEmailNote] = useState<Note>(null);
  const [busy, setBusy] = useState(false);

  async function changePassword(event: FormEvent) {
    event.preventDefault();
    if (next !== repeat) {
      setPasswordNote({ ok: false, text: t.passwordsDiffer });
      return;
    }
    setBusy(true);
    try {
      await postJson("/api/v1/account/password", { current, new: next });
      setCurrent("");
      setNext("");
      setRepeat("");
      setPasswordNote({ ok: true, text: t.profile.passwordChanged });
    } catch (problem) {
      setPasswordNote({ ok: false, text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  async function changeEmail(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const done = await postJson<{ email: string }>("/api/v1/account/email", {
        email,
        password: confirm,
      });
      props.onEmail(done.email);
      setEmail("");
      setConfirm("");
      setEmailNote({ ok: true, text: t.profile.emailChanged });
    } catch (problem) {
      setEmailNote({ ok: false, text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={t.profile.title} onClose={props.onClose}>
      <div className="who-card">
        <b>{fullName(props.me) || props.me.email}</b>
        <span>
          {[fullName(props.me) && props.me.email, t.roles[props.me.role] ?? props.me.role]
            .filter(Boolean)
            .join(DOT)}
        </span>
        {/* Имя видят коллеги: в заказе, в переписке, в журнале. Неверное человек сам не исправит. */}
        {!KEEPERS.includes(props.me.role) && <small>{t.profile.nameHint}</small>}
      </div>
      <ThemePart />
      <section className="form">
        <h3>{t.guide.title}</h3>
        <p className="form-hint">{t.guide.hint}</p>
        <button className="ghost compact" type="button" onClick={props.onGuide}>
          {t.guide.again}
        </button>
      </section>
      {!props.me.viewed && props.me.actions.includes("chat.work") && (
        <AlertsPart who={props.me.id} />
      )}
      <Fold title={t.profile.changePassword}>
        <form className="form" onSubmit={changePassword}>
          <PasswordField
            label={t.profile.current}
            autoComplete="current-password"
            value={current}
            onChange={setCurrent}
          />
          <PasswordField
            label={t.profile.newPassword}
            autoComplete="new-password"
            value={next}
            onChange={setNext}
          />
          <PasswordField
            label={t.profile.repeat}
            autoComplete="new-password"
            value={repeat}
            onChange={setRepeat}
          />
          <p className="form-hint">{t.passwordRules}</p>
          <NoteLine note={passwordNote} />
          <div className="actions">
            <button className="primary compact" type="submit" disabled={busy}>
              {t.profile.changePassword}
            </button>
          </div>
        </form>
      </Fold>
      <Fold title={t.profile.changeEmail}>
        <form className="form" onSubmit={changeEmail}>
          <TextField
            label={t.profile.newEmail}
            type="email"
            required
            value={email}
            onChange={setEmail}
          />
          <PasswordField
            label={t.profile.confirm}
            autoComplete="current-password"
            value={confirm}
            onChange={setConfirm}
          />
          <NoteLine note={emailNote} />
          <div className="actions">
            <button className="primary compact" type="submit" disabled={busy}>
              {t.profile.changeEmail}
            </button>
          </div>
        </form>
      </Fold>
      <SecondFactorPart me={props.me} onMe={props.onMe} />
      <Sessions />
      {props.me.role !== "platform_owner" && <ViewsPart />}
      <TelegramPart />
    </Modal>
  );
}
