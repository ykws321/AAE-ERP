import { useState } from "react";
import type { FormEvent } from "react";
import { postJson } from "../api";
import type { Me } from "../api";
import { problemText } from "../hooks";
import { t } from "../strings";
import { setThemeMode, themeMode, themeModes } from "../themeMode";
import type { ThemeMode } from "../themeMode";
import { Modal, NoteLine, PasswordField, TextField } from "../ui";
import type { Note } from "../ui";
import { CodeSetup } from "./SecondFactor";
import { Sessions } from "./Sessions";
import { ViewsPart } from "./Views";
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

export default function Profile(props: {
  me: Me;
  onClose: () => void;
  onEmail: (email: string) => void;
  onMe: (me: Me) => void;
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
      <p className="card-line">
        <b>{props.me.email}</b>
        <span>{t.roles[props.me.role] ?? props.me.role}</span>
      </p>
      <ThemePart />
      <form className="form" onSubmit={changePassword}>
        <h3>{t.profile.passwordTitle}</h3>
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
      <form className="form" onSubmit={changeEmail}>
        <h3>{t.profile.emailTitle}</h3>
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
      <SecondFactorPart me={props.me} onMe={props.onMe} />
      <Sessions />
      {props.me.role !== "platform_owner" && <ViewsPart />}
      <TelegramPart />
    </Modal>
  );
}
