import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { postJson } from "../api";
import type { Me } from "../api";
import { problemText, usePhone } from "../hooks";
import { copyText } from "../messages";
import { groupSecret } from "../secondFactor";
import { t } from "../strings";

type Started = { secret: string; uri: string; qr: string };

// Поле кода: 6 цифр, телефон показывает цифровую клавиатуру и подсказку кода из SMS.
export function CodeField(props: { value: string; onChange: (value: string) => void }) {
  return (
    <label className="field">
      {t.secondFactor.codeLabel}
      <input
        className="code-input"
        type="text"
        inputMode="numeric"
        autoComplete="one-time-code"
        pattern="[0-9 ]{6,7}"
        maxLength={7}
        required
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
      />
    </label>
  );
}

// Настройка кода: QR-код для приложения, ключ текстом, первый код включает второй фактор.
export function CodeSetup(props: { onDone: (me: Me) => void }) {
  const f = t.secondFactor;
  const [started, setStarted] = useState<Started | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  // Приложение кодов стоит на этом же телефоне: свой экран он не отсканирует (T62, круг 76).
  const phone = usePhone();

  async function start() {
    setBusy(true);
    setError("");
    try {
      setStarted(await postJson<Started>("/api/v1/account/totp/start"));
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  async function confirm(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      props.onDone(await postJson<Me>("/api/v1/account/totp/confirm", { code }));
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <div className="code-setup">
      <ol className="qr-steps">
        {(phone ? f.phoneSteps : f.steps).map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
      {!started && (
        <button className="primary compact" type="button" disabled={busy} onClick={start}>
          {phone ? f.showKey : f.showQr}
        </button>
      )}
      {started && (
        <form className="form" onSubmit={confirm}>
          {phone ? (
            <a className="ghost code-open" href={started.uri}>
              {f.openApp}
            </a>
          ) : (
            <img className="code-qr" src={started.qr} alt={f.qrAlt} width={240} height={240} />
          )}
          <p className="form-hint">
            {phone ? f.secretPhone : f.secretLabel}{" "}
            <b className="code-secret">{groupSecret(started.secret)}</b>
          </p>
          <button
            className="link"
            type="button"
            onClick={async () => setCopied(await copyText(started.secret))}
          >
            {copied ? f.copied : f.copy}
          </button>
          <CodeField value={code} onChange={setCode} />
          <button className="primary compact" type="submit" disabled={busy}>
            {f.confirm}
          </button>
        </form>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

// Экран до работы: роли с обязательным кодом настраивают второй фактор после пароля.
export default function SecondFactorGate(props: {
  me: Me;
  brand: ReactNode;
  onDone: (me: Me) => void;
  onLogout: () => void;
}) {
  const f = t.secondFactor;
  return (
    <main className="login">
      <div className="surface code-gate">
        {props.brand}
        <h2>{f.gateTitle}</h2>
        <p className="muted">{f.gateHint(t.roles[props.me.role] ?? props.me.role)}</p>
        <CodeSetup onDone={props.onDone} />
        <button className="link" type="button" onClick={props.onLogout}>
          {t.logout}
        </button>
      </div>
    </main>
  );
}
