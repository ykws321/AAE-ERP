import { useState } from "react";
import type { FormEvent } from "react";
import { getJson, postJson } from "../api";
import { useDealsMeta } from "../deals";
import { nameText } from "../dialogName";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { Client } from "../types";
import { ErrorLine, Modal, Reading } from "../ui";

const h = t.clients.hand;

type Handed = { to: string; deals: number; orders: number; closed: number };

// Передать клиента другому менеджеру (T63, D-373): своего отдаёт менеджер, любого — РОП. С клиентом
// уходит открытая работа: сделку и заказ видит только их сотрудник.
export function HandWindow(props: { client: Client; onClose: (client: Client | null) => void }) {
  const { client } = props;
  const meta = useDealsMeta();
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState<{ moved: Handed; client: Client } | null>(null);

  async function send(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const moved = await postJson<Handed>(`/api/v1/deals/clients/${client.id}/hand`, {
        owner_id: Number(to),
      });
      setDone({ moved, client: await getJson<Client>(`/api/v1/clients/${client.id}`) });
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      title={h.title(nameText(client.name))}
      onClose={() => props.onClose(done?.client ?? null)}
    >
      {!meta && <Reading error="" onRetry={() => undefined} />}
      {meta && !done && (
        <form className="form" onSubmit={send}>
          <label className="field">
            {h.to}
            <select value={to} onChange={(event) => setTo(event.target.value)}>
              <option value="">{h.pick}</option>
              {meta.people.map((one) => (
                <option key={one.id} value={one.id} disabled={one.away}>
                  {one.away ? h.away(one.name) : one.name}
                </option>
              ))}
            </select>
          </label>
          <p className="form-hint">{h.what}</p>
          <p className="form-hint">{h.last}</p>
          {error && <ErrorLine text={error} />}
          <div className="actions">
            <button className="primary" type="submit" disabled={busy || !to}>
              {h.send}
            </button>
          </div>
        </form>
      )}
      {done && (
        <>
          <p className="ok-line" role="status">
            {h.done(done.moved.to)} {h.moved(done.moved.deals, done.moved.orders)}
          </p>
          {done.moved.closed > 0 && <p className="alert-line warn">{h.blind}</p>}
        </>
      )}
    </Modal>
  );
}
