// Полоса «Вернуть» над меню телефона и внизу экрана компьютера (T62, D-237). Стоит 1 минуту, до
// следующего шага или до ухода из раздела. В окне строка остаётся на своём месте: UndoRow.
import { useEffect, useState, useSyncExternalStore } from "react";
import { RotateCcw, X } from "lucide-react";
import { problemText } from "./hooks";
import { t } from "./strings";
import { UNDO_SHOWN, dropUndo, readUndo, watchUndo } from "./undo";
import type { UndoOffer } from "./undo";

export function UndoBar({ place }: { place: string }) {
  const shown = useSyncExternalStore(watchUndo, readUndo);
  // Ушёл из раздела — прежняя строка уже не перед глазами.
  useEffect(() => dropUndo, [place]);
  // Полоса объявлена до появления текста: так её читает программа чтения с экрана.
  return (
    <div className="undo-place" role="status">
      {shown && <Bar key={shown.id} offer={shown} />}
    </div>
  );
}

function Bar({ offer }: { offer: UndoOffer }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(dropUndo, UNDO_SHOWN);
    return () => window.clearTimeout(timer);
  }, []);

  async function back() {
    setBusy(true);
    try {
      await offer.back();
      if (readUndo() === offer) dropUndo();
      offer.after();
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <div className="undo-bar">
      <span className={error ? "error" : "undo-text"}>{error || offer.text}</span>
      <button className="ghost compact with-icon" type="button" disabled={busy} onClick={back}>
        <RotateCcw aria-hidden="true" />
        {t.undo.back}
      </button>
      <button className="icon-button" type="button" aria-label={t.close} onClick={dropUndo}>
        <X aria-hidden="true" />
      </button>
    </div>
  );
}

// То же в окне: строка остаётся на своём месте с ответом и кнопкой. Шаг назад не вернуть — без кнопки.
export function UndoRow(props: { text: string; busy: boolean; onBack?: () => void }) {
  return (
    <p className="undo-row" role="status">
      <span>{props.text}</span>
      {props.onBack && (
        <button className="link" type="button" disabled={props.busy} onClick={props.onBack}>
          {t.undo.back}
        </button>
      )}
    </p>
  );
}
