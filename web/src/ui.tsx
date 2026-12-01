import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Eye, EyeOff, X } from "lucide-react";
import { t } from "./strings";

// Окно поверх экрана. Материал — плотная поверхность с тенью. На телефоне окно выезжает снизу.
export function Modal(props: {
  title: string;
  onClose: () => void;
  wide?: boolean;
  // Окно-карточка: свойства слева, работа справа.
  xl?: boolean;
  sticky?: boolean;
  children: ReactNode;
}) {
  const box = useRef<HTMLDialogElement>(null);
  const heading = useId();

  useEffect(() => {
    const dialog = box.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);

  return (
    <dialog
      ref={box}
      className={["modal", props.wide && "wide", props.xl && "xl"].filter(Boolean).join(" ")}
      aria-labelledby={heading}
      onClose={props.onClose}
      onClick={(event) => {
        if (!props.sticky && event.target === box.current) box.current.close();
      }}
    >
      <header className="modal-head">
        <h2 id={heading}>{props.title}</h2>
        <button
          className="icon-button"
          type="button"
          aria-label={t.close}
          title={t.close}
          onClick={() => box.current?.close()}
        >
          <X aria-hidden="true" />
        </button>
      </header>
      <div className="modal-body">{props.children}</div>
    </dialog>
  );
}

export function Empty({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <b>{title}</b>
      {hint && <p>{hint}</p>}
      {children}
    </div>
  );
}

// Итог действия в форме: успех (зелёная строка) или ошибка.
export type Note = { ok: boolean; text: string } | null;

export function NoteLine({ note }: { note: Note }) {
  if (!note) return null;
  return (
    <p className={note.ok ? "ok-line" : "error"} role={note.ok ? "status" : "alert"}>
      {note.text}
    </p>
  );
}

export function ErrorLine({ text, onRetry }: { text: string; onRetry?: () => void }) {
  return (
    <p className="error" role="alert">
      {text}{" "}
      {onRetry && (
        <button className="link" type="button" onClick={onRetry}>
          {t.retry}
        </button>
      )}
    </p>
  );
}

// Поле пароля с кнопкой «показать». Человек видит, что он ввёл.
export function PasswordField(props: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  autoComplete: "current-password" | "new-password" | "off";
}) {
  const [shown, setShown] = useState(false);
  const Icon = shown ? EyeOff : Eye;
  const hint = shown ? t.hidePassword : t.showPassword;
  return (
    <label className="field">
      {props.label}
      <span className="password">
        <input
          type={shown ? "text" : "password"}
          autoComplete={props.autoComplete}
          required
          value={props.value}
          onChange={(event) => props.onChange(event.target.value)}
        />
        <button
          className="icon-button"
          type="button"
          aria-label={hint}
          title={hint}
          onClick={() => setShown(!shown)}
        >
          <Icon aria-hidden="true" />
        </button>
      </span>
    </label>
  );
}

export function TextField(props: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: "text" | "email" | "tel" | "date";
  autoComplete?: string;
  required?: boolean;
}) {
  return (
    <label className="field">
      {props.label}
      <input
        type={props.type ?? "text"}
        autoComplete={props.autoComplete ?? "off"}
        required={props.required}
        value={props.value}
        onChange={(event) => props.onChange(event.target.value)}
      />
    </label>
  );
}
