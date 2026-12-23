import { useState } from "react";
import { getJson, postJson } from "../api";
import { DOT, formatDate, formatPhone } from "../format";
import { refusal, useList } from "../hooks";
import { t } from "../strings";
import type { Client, Pair, PairPage } from "../types";
import { nameText } from "../dialogName";
import { ErrorLine, FaultLine, Modal } from "../ui";
import type { Fault } from "../ui";
import { UndoRow } from "../UndoBar";

const PAIRS = "/api/v1/clients/pairs";

function Side({ client, busy, onKeep }: { client: Client; busy: boolean; onKeep?: () => void }) {
  const facts = [
    client.city,
    client.contact_person,
    client.activity,
    client.status ? t.clientStatus[client.status] : "",
    formatDate(client.last_contact_on),
    client.manager_name || client.owner_name,
  ];
  return (
    <div className="side">
      <div className="side-text">
        <b>{nameText(client.name)}</b>
        <span className="num">
          {client.contacts.length > 0
            ? client.contacts.map((contact) => formatPhone(contact.phone)).join(", ")
            : t.clients.noPhone}
        </span>
        <small>{facts.filter(Boolean).join(DOT)}</small>
        {client.note && <small className="side-note">{client.note}</small>}
      </div>
      {onKeep && (
        <button className="ghost" type="button" disabled={busy} onClick={onKeep}>
          {t.pairs.keep}
        </button>
      )}
    </div>
  );
}

// Вопросы о похожих клиентах. Человек отвечает: 1 клиент или 2 разных.
// head — у человека есть право руководителя: новый поиск и пары 2 разных менеджеров.
export default function Pairs({
  head,
  onClose,
}: {
  head: boolean;
  onClose: (changed: boolean) => void;
}) {
  const [done, setDone] = useState<number[]>([]);
  const list = useList<Pair, PairPage>(
    (offset) => getJson<PairPage>(PAIRS, { offset, limit: 20 }),
    "open",
  );
  // На сколько ответы и возвраты изменили число вопросов после чтения списка.
  const [shift, setShift] = useState<{ data: PairPage | null; by: number }>({ data: null, by: 0 });
  const [merged, setMerged] = useState(false);
  const [busy, setBusy] = useState(false);
  // Пара, на которую не записался ответ: окно не прыгает от неё к началу списка.
  const [fault, setFault] = useState<Fault>(null);
  const [note, setNote] = useState("");
  // «Разные клиенты»: вопрос закрыт, но строка стоит на месте с «Вернуть» (D-237).
  const shown = list.items;
  const moved = shift.data === list.data ? shift.by : 0;
  const left = Math.max((list.data?.total ?? 0) + moved, 0);
  const count = (by: number) => setShift({ data: list.data, by: moved + by });

  async function run(at: string, work: () => Promise<void>) {
    setBusy(true);
    setFault(null);
    setNote("");
    try {
      await work();
    } catch (problem) {
      setFault(refusal(at, problem));
    } finally {
      setBusy(false);
    }
  }

  function answer(pair: Pair, verdict: "same" | "different", keep?: number) {
    void run(`pair/${pair.id}`, async () => {
      await postJson(`${PAIRS}/${pair.id}`, { verdict, keep });
      if (verdict === "same") {
        // Слияние убирает карточку. Вопросы с этой карточкой сервер снял: читаем список заново.
        const [kept, gone] = pair.low.id === keep ? [pair.low, pair.high] : [pair.high, pair.low];
        setNote(t.pairs.merged(nameText(kept.name), nameText(gone.name)));
        setMerged(true);
        setDone([]);
        list.reload();
      } else {
        setDone((ids) => [...ids, pair.id]);
        count(-1);
      }
    });
  }

  function reopen(pair: Pair) {
    void run(`pair/${pair.id}`, async () => {
      await postJson(`${PAIRS}/${pair.id}/reopen`);
      setDone((ids) => ids.filter((id) => id !== pair.id));
      count(1);
    });
  }

  function scan() {
    void run("scan", async () => {
      const result = await postJson<{ merged: number; new_questions: number }>(`${PAIRS}/scan`);
      setNote(t.pairs.scanned(result.merged, result.new_questions));
      if (result.merged > 0) setMerged(true);
      setDone([]);
      list.reload();
    });
  }

  return (
    <Modal title={t.pairs.title} wide sticky onClose={() => onClose(merged)}>
      {left > 0 && <p className="muted hint">{t.pairs.hint}</p>}
      <div className="pairs-bar">
        <span className="num">{list.data ? t.pairs.left(left) : list.error ? "" : t.loading}</span>
        {head && (
          <button className="link" type="button" disabled={busy} onClick={scan}>
            {busy ? t.pairs.scanning : t.pairs.scan}
          </button>
        )}
      </div>
      {note && (
        <p className="ok-line" role="status">
          {note}
        </p>
      )}
      <FaultLine fault={fault} at="scan" />
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {/* Поиск не удался: «не нашла» было бы неправдой. */}
      {list.data && !fault && shown.length === 0 && left === 0 && (
        <p className="muted">{t.pairs.empty}</p>
      )}
      <ul className="pairs" aria-busy={busy || list.busy}>
        {shown.map((pair) => {
          const open = head || !pair.needs_head;
          if (done.includes(pair.id)) {
            const text = t.undo.different(nameText(pair.low.name), nameText(pair.high.name));
            return (
              <li key={pair.id}>
                <UndoRow text={text} busy={busy} onBack={() => reopen(pair)} />
                <FaultLine fault={fault} at={`pair/${pair.id}`} />
              </li>
            );
          }
          return (
            <li key={pair.id}>
              <p className="pair-why">
                <span className="badge num">{t.pairs.likeness(Math.round(pair.score * 100))}</span>
                {pair.reasons.map((code) => (
                  <span className="badge" key={code}>
                    {t.pairReasons[code] ?? code}
                  </span>
                ))}
              </p>
              <div className="pair-sides">
                <Side
                  client={pair.low}
                  busy={busy}
                  onKeep={open ? () => answer(pair, "same", pair.low.id) : undefined}
                />
                <Side
                  client={pair.high}
                  busy={busy}
                  onKeep={open ? () => answer(pair, "same", pair.high.id) : undefined}
                />
              </div>
              {open ? (
                <button
                  className="link"
                  type="button"
                  disabled={busy}
                  onClick={() => answer(pair, "different")}
                >
                  {t.pairs.different}
                </button>
              ) : (
                <p className="muted pair-note">{t.pairs.needsHead}</p>
              )}
              <FaultLine
                fault={fault}
                at={`pair/${pair.id}`}
                onFresh={() => {
                  setFault(null);
                  setDone([]);
                  list.reload();
                }}
              />
            </li>
          );
        })}
      </ul>
      {shown.length > 0 && shown.length < (list.data?.total ?? 0) && (
        <button className="ghost more" type="button" disabled={list.busy} onClick={list.more}>
          {t.more}
        </button>
      )}
    </Modal>
  );
}
