import { useCallback, useEffect, useState } from "react";
import { Wallet } from "lucide-react";
import { getJson } from "../api";
import { browserStore } from "../browser";
import { readHiddenAt, remindDue, saveHiddenAt } from "../paycheck";
import { t } from "../strings";

const p = t.payments;
// Проверка «пора ли» — раз в 5 минут: плашка встаёт не позже 5 минут после часа.
const TICK_MS = 300_000;

type Attention = { new: number; due: number };

// Напоминание о проверке оплат (T32, D-168): раз в час, пока есть отгрузки без отметки
// или обещания на сегодня. Плавающая плашка: плотная поверхность с тенью окна, не стекло
// (стекло — только нижнее меню телефона, design.md).
export default function PayReminder(props: { away: boolean; onOpen: () => void }) {
  // Счётчики последней проверки; null — плашки нет: не пора, скрыта или ошибка сети.
  const [found, setFound] = useState<Attention | null>(null);

  const tick = useCallback(() => {
    if (!remindDue(readHiddenAt(browserStore()), Date.now())) return;
    getJson<Attention>("/api/v1/payments/attention")
      .then(setFound)
      .catch(() => setFound(null));
  }, []);

  useEffect(() => {
    const timer = window.setInterval(tick, TICK_MS);
    return () => window.clearInterval(timer);
  }, [tick]);
  // Вход в CRM и уход из «Проверки оплат»: счётчики свежие, без старых чисел.
  useEffect(() => {
    if (!props.away) tick();
  }, [props.away, tick]);

  function hide() {
    saveHiddenAt(browserStore(), Date.now());
    setFound(null);
  }

  if (props.away || !found || found.new + found.due === 0) return null;
  return (
    <div className="pay-remind" role="status">
      <Wallet aria-hidden="true" />
      <p className="num">{p.remind(found.new, found.due)}</p>
      <div className="pay-remind-actions">
        <button
          type="button"
          className="primary compact"
          onClick={() => {
            hide();
            props.onOpen();
          }}
        >
          {p.remindOpen}
        </button>
        <button type="button" className="ghost compact" onClick={hide}>
          {p.remindHide}
        </button>
      </div>
    </div>
  );
}
