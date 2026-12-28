import { useState } from "react";
import { getJson, postJson } from "../api";
import type { Me } from "../api";
import { DOT, formatDate } from "../format";
import { refusal, useLeft, useList } from "../hooks";
import { nameText } from "../dialogName";
import { t } from "../strings";
import type { Buyer, BuyerPage, Client } from "../types";
import { ErrorLine, FaultLine, Modal, MoreButton } from "../ui";
import type { Fault } from "../ui";
import { UndoRow } from "../UndoBar";
import { money } from "../orders";
import ClientForm from "./ClientForm";
import ClientPick from "./ClientPick";

const BUYERS = "/api/v1/clients/buyers";
const b = t.buyers;

// Покупатели 1С без карточки CRM (T72). Человек отвечает: чья это карточка, или карточка не нужна.
// Без связи CRM не видит прошлых покупок клиента и считает его новым.
export default function Buyers(props: { me: Me; onClose: (changed: boolean) => void }) {
  const { me, onClose } = props;
  const list = useList<Buyer, BuyerPage>(
    (offset) => getJson<BuyerPage>(BUYERS, { offset, limit: 20 }),
    "open",
  );
  // Ответ закрывает строку, но она стоит на месте с «Вернуть» (D-237). Новую карточку «Вернуть» не
  // удаляет: у такой строки кнопки нет.
  const [done, setDone] = useState<Record<number, { text: string; undo: boolean }>>({});
  const [busy, setBusy] = useState(false);
  const [changed, setChanged] = useState(false);
  const [fault, setFault] = useState<Fault>(null);
  const [picking, setPicking] = useState<Buyer | null>(null);
  const [creating, setCreating] = useState<Buyer | null>(null);
  const [left, count] = useLeft(list.data);

  async function run(buyer: Buyer, work: () => Promise<void>) {
    setBusy(true);
    setFault(null);
    try {
      await work();
      setChanged(true);
    } catch (problem) {
      setFault(refusal(`buyer/${buyer.id}`, problem));
    } finally {
      setBusy(false);
    }
  }

  function link(buyer: Buyer, clientId: number, card: string, undo = true) {
    void run(buyer, async () => {
      await postJson(`${BUYERS}/${buyer.id}`, { client_id: clientId });
      const text = b.linked(nameText(buyer.name), nameText(card));
      setDone((old) => ({ ...old, [buyer.id]: { text, undo } }));
      count(-1);
    });
  }

  function skip(buyer: Buyer) {
    void run(buyer, async () => {
      await postJson(`${BUYERS}/${buyer.id}`, { client_id: null });
      const text = b.skipped(nameText(buyer.name));
      setDone((old) => ({ ...old, [buyer.id]: { text, undo: true } }));
      count(-1);
    });
  }

  function reopen(buyer: Buyer) {
    void run(buyer, async () => {
      await postJson(`${BUYERS}/${buyer.id}/reopen`);
      setDone(({ [buyer.id]: _gone, ...rest }) => rest);
      count(1);
    });
  }

  return (
    <Modal title={b.title} wide sticky onClose={() => onClose(changed)}>
      <p className="muted hint">{b.hint}</p>
      <div className="pairs-bar">
        <span className="num">{list.data ? b.left(left) : list.error ? "" : t.loading}</span>
      </div>
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {list.data && list.items.length === 0 && <p className="muted">{b.empty}</p>}
      <ul className="pairs" aria-busy={busy || list.busy}>
        {list.items.map((buyer) => (
          <li key={buyer.id}>
            {done[buyer.id] ? (
              <UndoRow
                text={done[buyer.id].text}
                busy={busy}
                onBack={done[buyer.id].undo ? () => reopen(buyer) : undefined}
              />
            ) : (
              <>
                <div className="buyer-head">
                  <b>{nameText(buyer.name)}</b>
                  <b className="num">{money(buyer.sum)}</b>
                  <small className="num">
                    {[
                      buyer.bin && b.bin(buyer.bin),
                      b.sales(buyer.sales),
                      b.last(formatDate(buyer.last_on)),
                    ]
                      .filter(Boolean)
                      .join(DOT)}
                  </small>
                </div>
                {buyer.cards.map(({ client, reason }) => (
                  <div className="side buyer-card" key={client.id}>
                    <div className="side-text">
                      <b>{nameText(client.name)}</b>
                      <small className="num">
                        {[t.pairReasons[reason], ...facts(client)].join(DOT)}
                      </small>
                    </div>
                    <button
                      className="ghost"
                      type="button"
                      disabled={busy}
                      onClick={() => link(buyer, client.id, client.name)}
                    >
                      {b.same}
                    </button>
                  </div>
                ))}
                <div className="buyer-actions">
                  <button
                    className="link"
                    type="button"
                    disabled={busy}
                    onClick={() => setPicking(buyer)}
                  >
                    {b.pick}
                  </button>
                  <button
                    className="link"
                    type="button"
                    disabled={busy}
                    onClick={() => setCreating(buyer)}
                  >
                    {b.create}
                  </button>
                  <button
                    className="link"
                    type="button"
                    disabled={busy}
                    onClick={() => skip(buyer)}
                  >
                    {b.skip}
                  </button>
                </div>
              </>
            )}
            <FaultLine
              fault={fault}
              at={`buyer/${buyer.id}`}
              onFresh={() => {
                setFault(null);
                setDone({});
                list.reload();
              }}
            />
          </li>
        ))}
      </ul>
      {list.items.length > 0 && list.items.length < (list.data?.total ?? 0) && (
        <MoreButton busy={list.busy} failed={list.failed} onMore={list.more} />
      )}
      {picking && (
        <ClientPick
          title={b.pickTitle(nameText(picking.name))}
          onPick={(id, name) => {
            link(picking, id, name);
            setPicking(null);
          }}
          onClose={() => setPicking(null)}
        />
      )}
      {creating && (
        <ClientForm
          me={me}
          client={null}
          draft={{ name: creating.name, bin: creating.bin, status: "active" }}
          onClose={(saved) => {
            if (saved) link(creating, saved.id, saved.name, false);
            setCreating(null);
          }}
        />
      )}
    </Modal>
  );
}

function facts(client: Client): string[] {
  const phone = client.contacts[0]?.phone;
  return [
    client.city,
    phone ? nameText(phone) : t.clients.noPhone,
    client.bin && b.bin(client.bin),
    client.manager_name || client.owner_name,
  ].filter(Boolean);
}
