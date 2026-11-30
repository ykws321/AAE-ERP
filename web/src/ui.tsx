import { useEffect, useId, useRef } from "react";
import type { ReactNode } from "react";
import { X } from "lucide-react";
import { t } from "./strings";

// Окно поверх экрана. Материал — стекло: окно плавает над рабочей областью.
export function Modal(props: {
  title: string;
  onClose: () => void;
  wide?: boolean;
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
      className={props.wide ? "modal glass wide" : "modal glass"}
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

export function Empty({ title, hint, children }: { title: string; hint?: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <b>{title}</b>
      {hint && <p>{hint}</p>}
      {children}
    </div>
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
