import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { getJson, postJson } from "../api";
import { useViews, useStartView } from "../nav";
import { formatDate, shiftDay, today } from "../format";
import { problemText, usePulse, useReveal, useToday } from "../hooks";
import { money } from "../orders";
import { METHODS, onecText, stateText, stateTone, whoText } from "../paycheck";
import { t } from "../strings";
import type { Me } from "../api";
import { useKept } from "../place";
import type { PayCheck, PayChecks } from "../types";
import { DayField, Empty, ErrorLine, FaultLine, LongText, OnecLate, SectionHead } from "../ui";
import type { Fault } from "../ui";
import ClientName from "./ClientName";
import OrderName from "./OrderName";

const p = t.payments;
const URL = "/api/v1/payments/checks";
const SCOPES = ["day", "waiting", "unpaid"];
// Пределы сервера (payments/service.py): срок обещания и длина заметки.
const WAIT_MAX_DAYS = 60;
const NOTE_MAX = 255;

type Mark = { state: string; method?: string; wait_until?: string; note?: string };

// Проверка оплат (T32, D-168): отметка оплаты у каждой отгрузки за день и перенесённых.
export default function Payments(props: { me: Me }) {
  const [scope, setScope] = useStartView("day");
  // Сегодня идёт за часами, а день, который выбрал человек, стоит.
  const now = useToday();
  const [picked, setPicked] = useKept("payments.day", "");
  const day = picked || now;
  const [data, setData] = useState<PayChecks | null>(null);
  // Отметка не записана: отказ стоит в строке оплаты, пока человек не отметит снова или не уйдёт
  // с этого дня. Вверху списка его принимали за отказ всей страницы (T62, круг 45).
  // «Повторить» — только для чтения: после него отметки всё равно не было бы.
  const [failed, setFailed] = useState<Fault>(null);
  const [error, setError] = useState("");
  const canMark = props.me.actions.includes("payments.check");

  const load = useCallback(() => {
    const params = scope === "day" ? { scope, day } : { scope };
    return getJson<PayChecks>(URL, params)
      .then((answer) => {
        setData(answer);
        setError("");
      })
      .catch((problem) => setError(problemText(problem)));
  }, [scope, day]);

  useEffect(() => {
    void load();
  }, [load]);
  usePulse(() => void load());

  const counts = data?.counts;
  const views = useMemo(
    () =>
      SCOPES.map((key) => ({
        key,
        label: p.views[key],
        count: counts
          ? key === "day"
            ? counts.new + counts.due
            : key === "waiting"
              ? counts.waiting
              : counts.unpaid
          : null,
        alarm: key === "day" && !!counts && counts.new + counts.due > 0,
      })),
    [counts],
  );
  useViews(views, scope, setScope);

  const place = (row: PayCheck) => `${scope}|${day}|${row.id}`;
  async function save(row: PayCheck, mark: Mark): Promise<boolean> {
    try {
      const fresh = await postJson<PayCheck>(`${URL}/${row.id}`, mark);
      setData((old) =>
        old
          ? {
              ...old,
              rows: old.rows.map((item) =>
                item.id === row.id ? { ...fresh, carried: item.carried } : item,
              ),
            }
          : old,
      );
      setFailed(null);
      void load();
      return true;
    } catch (problem) {
      setFailed({ at: place(row), text: problemText(problem) });
      return false;
    }
  }

  const shown = data && data.scope === scope ? data.rows : null;
  return (
    <>
      <SectionHead hint={p.hint} />
      <OnecLate what="payments" />
      {scope === "day" && (
        <div className="pay-bar">
          <DayField
            label={p.day}
            value={day}
            max={shiftDay(now, 1)}
            onChange={(next) => {
              if (next) setPicked(next === now ? "" : next);
            }}
          />
          {counts && <p className="muted num">{p.counts(counts.new, counts.due, counts.paid)}</p>}
        </div>
      )}
      {error && <ErrorLine text={error} onRetry={() => void load()} />}
      {!shown && !error && <p className="muted loading">{t.loading}</p>}
      {shown && shown.length === 0 && <Empty title={p.empty[scope]} />}
      {shown && shown.length > 0 && (
        <ul className="pay-list">
          {shown.map((row) => (
            <PayRow
              key={`${now}:${row.id}`}
              row={row}
              canMark={canMark}
              refused={<FaultLine fault={failed} at={place(row)} />}
              onSave={save}
            />
          ))}
        </ul>
      )}
    </>
  );
}

function PayRow(props: {
  row: PayCheck;
  canMark: boolean;
  refused: ReactNode;
  onSave: (row: PayCheck, mark: Mark) => Promise<boolean>;
}) {
  const { row } = props;
  const [open, setOpen] = useState<"" | "paid" | "waiting">("");
  const [until, setUntil] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const box = useReveal<HTMLLIElement>(open);

  async function send(mark: Mark) {
    setBusy(true);
    const done = await props.onSave(row, mark);
    setBusy(false);
    if (done) setOpen("");
  }

  // Обещанный день и заметка — те, что стоят в строке сейчас. Форма предлагала завтра, и правка
  // заметки молча переносила обещание клиента (T62, круг 122).
  function openWaiting() {
    const promised = row.wait_until ?? "";
    setUntil(promised >= today() ? promised : shiftDay(today(), 1));
    setNote(row.note);
    setOpen("waiting");
  }

  const who = whoText(row);
  const onec = onecText(row);
  return (
    <li className={`pay-row state-${stateTone(row)}`} ref={box}>
      <div className="pay-head">
        <b>{row.client ? <ClientName id={row.client_id} name={row.client} /> : "—"}</b>
        <span className="num">{money(row.total)}</span>
      </div>
      <div className="pay-meta">
        {row.order_id !== null &&
          (row.order_open ? (
            <OrderName id={row.order_id} text={p.order(row.order_id)} />
          ) : (
            <span className="num">{p.order(row.order_id)}</span>
          ))}
        {row.number && <span>{p.waybill(row.number)}</span>}
        <span className="num">{formatDate(row.day)}</span>
        {row.carried && <span className="badge">{p.carried}</span>}
      </div>
      <div className="pay-state">
        <span className={`badge pay-${stateTone(row)}`}>{stateText(row)}</span>
        {who && <small>{who}</small>}
      </div>
      {onec && <small className="num">{onec}</small>}
      {row.hint && row.state !== "paid" && <p className="pay-hint">{p.found(row.hint)}</p>}
      {row.note && <small>{row.note}</small>}
      {props.canMark && !row.nothing_due && (
        <div className="pay-actions">
          <button
            type="button"
            className={open === "paid" ? "primary compact" : "ghost compact"}
            disabled={busy}
            aria-expanded={open === "paid"}
            onClick={() => setOpen(open === "paid" ? "" : "paid")}
          >
            {p.markPaid}
          </button>
          <button
            type="button"
            className={open === "waiting" ? "primary compact" : "ghost compact"}
            disabled={busy}
            aria-expanded={open === "waiting"}
            onClick={() => (open === "waiting" ? setOpen("") : openWaiting())}
          >
            {p.markWaiting}
          </button>
          <button
            type="button"
            className="ghost compact"
            disabled={busy || row.state === "unpaid"}
            onClick={() => void send({ state: "unpaid" })}
          >
            {p.markUnpaid}
          </button>
        </div>
      )}
      {open === "paid" && (
        <div className="pay-choice" role="group" aria-label={p.method}>
          {METHODS.map((method) => (
            <button
              key={method}
              type="button"
              className="ghost compact"
              disabled={busy}
              onClick={() => void send({ state: "paid", method })}
            >
              {p.methods[method]}
            </button>
          ))}
        </div>
      )}
      {open === "waiting" && (
        <form
          className="pay-choice"
          onSubmit={(event) => {
            event.preventDefault();
            void send({ state: "waiting", wait_until: until, note });
          }}
        >
          <label className="day-field">
            <span>{p.waitDay}</span>
            <input
              type="date"
              required
              value={until}
              min={today()}
              max={shiftDay(today(), WAIT_MAX_DAYS)}
              onChange={(event) => setUntil(event.target.value)}
            />
          </label>
          <label className="day-field pay-note">
            <span>{p.note}</span>
            <LongText
              line
              limit={NOTE_MAX}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </label>
          <button type="submit" className="primary compact" disabled={busy}>
            {p.save}
          </button>
        </form>
      )}
      {props.refused}
    </li>
  );
}
