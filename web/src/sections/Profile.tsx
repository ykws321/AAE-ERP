import { useState } from "react";
import type { FormEvent } from "react";
import { postJson } from "../api";
import type { Me } from "../api";
import { problemText } from "../hooks";
import { t } from "../strings";
import { Modal, PasswordField, TextField } from "../ui";

type Note = { ok: boolean; text: string } | null;

function NoteLine({ note }: { note: Note }) {
  if (!note) return null;
  return (
    <p className={note.ok ? "ok-line" : "error"} role={note.ok ? "status" : "alert"}>
      {note.text}
    </p>
  );
}

// Профиль: человек меняет свой пароль и свою почту. Оба действия требуют текущий пароль.
export default function Profile(props: {
  me: Me;
  onClose: () => void;
  onEmail: (email: string) => void;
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
        <button className="primary compact" type="submit" disabled={busy}>
          {t.profile.changePassword}
        </button>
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
        <button className="primary compact" type="submit" disabled={busy}>
          {t.profile.changeEmail}
        </button>
      </form>
    </Modal>
  );
}
