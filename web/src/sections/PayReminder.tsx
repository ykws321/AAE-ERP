import { useCallback, useEffect, useState } from "react";
import { Wallet, X } from "lucide-react";
import { getJson } from "../api";
import { browserStore } from "../browser";
import { readHiddenAt, remindDue, saveHiddenAt } from "../paycheck";
import { t } from "../strings";

const p = t.payments;
// Проверка «пора ли» — раз в 5 минут: полоса встаёт не позже 5 минут после часа.
const TICK_MS = 300_000;

type Attention = { new: number; due: number };

// Напоминание о проверке оплат (T32, D-168): раз в час, пока есть отгрузки без отметки
// или обещания на сегодня. Полоса над экраном: плавающая плашка закрывала строки списка
// и кнопку отправки в «Сообщениях» (T62).
export default function PayReminder(props: { who: number; away: boolean; onOpen: () => void }) {
  const { who } = props;
  // Счётчики последней проверки; null — полосы нет: не пора, скрыта или ошибка сети.
  const [found, setFound] = useState<Attention | null>(null);

  const tick = useCallback(() => {
    if (!remindDue(readHiddenAt(browserStore(), who), Date.now())) return;
    getJson<Attention>("/api/v1/payments/attention")
      .then(setFound)
      .catch(() => setFound(null));
  }, [who]);

  useEffect(() => {
    const timer = window.setInterval(tick, TICK_MS);
    return () => window.clearInterval(timer);
  }, [tick]);
  // Вход в CRM и уход из «Проверки оплат»: счётчики свежие, без старых чисел.
  useEffect(() => {
    if (!props.away) tick();
  }, [props.away, tick]);

  function hide() {
    saveHiddenAt(browserStore(), Date.now(), who);
    setFound(null);
  }

  if (props.away || !found || found.new + found.due === 0) return null;
  return (
    <div className="top-band" role="status">
      <Wallet aria-hidden="true" />
      <p>
        <b>{p.remindTitle}</b>
        <small className="num">{p.remind(found.new, found.due)}</small>
      </p>
      <button
        type="button"
        className="ghost compact"
        onClick={() => {
          hide();
          props.onOpen();
        }}
      >
        {p.remindOpen}
      </button>
      <button
        type="button"
        className="icon-button"
        aria-label={p.remindHide}
        title={p.remindHide}
        onClick={hide}
      >
        <X aria-hidden="true" />
      </button>
    </div>
  );
}
