import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { setup } from "../api";
import type { Me } from "../api";
import { problemText } from "../hooks";
import { t } from "../strings";
import { PasswordField, TextField } from "../ui";

// Первый запуск: в системе нет пользователей. Человек создаёт владельца платформы в браузере.
export default function SetupForm(props: {
  needCode: boolean;
  brand: ReactNode;
  onDone: (me: Me) => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (password !== repeat) {
      setError(t.passwordsDiffer);
      return;
    }
    setBusy(true);
    setError("");
    try {
      props.onDone(await setup(email, password, code));
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <form className="surface" onSubmit={submit}>
        {props.brand}
        <h2>{t.setup.title}</h2>
        <p className="form-hint">{t.setup.hint}</p>
        <TextField
          label={t.setup.email}
          type="email"
          autoComplete="username"
          required
          value={email}
          onChange={setEmail}
        />
        <PasswordField
          label={t.setup.password}
          autoComplete="new-password"
          value={password}
          onChange={setPassword}
        />
        <PasswordField
          label={t.setup.repeat}
          autoComplete="new-password"
          value={repeat}
          onChange={setRepeat}
        />
        <p className="form-hint">{t.passwordRules}</p>
        {props.needCode && (
          <TextField label={t.setup.code} required value={code} onChange={setCode} />
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button className="primary" type="submit" disabled={busy}>
          {busy ? t.setup.wait : t.setup.submit}
        </button>
      </form>
    </main>
  );
}
