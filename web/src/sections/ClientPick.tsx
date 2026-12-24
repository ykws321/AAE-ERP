import { useState } from "react";
import { Plus, Search } from "lucide-react";
import { getJson } from "../api";
import { nameText } from "../dialogName";
import { PICK, useSearch } from "../hooks";
import { t } from "../strings";
import { Modal, SearchCut, SearchNote } from "../ui";

const o = t.orders;

// Выбор клиента для нового заказа или новой претензии (S45).
export default function ClientPick(props: {
  title?: string;
  onPick: (clientId: number, name: string) => void;
  onClose: () => void;
}) {
  const [text, setText] = useState("");
  const search = useSearch(text, (q) =>
    getJson<{ id: number; name: string; city: string }[]>("/api/v1/orders/clients", { q }),
  );
  return (
    <Modal title={props.title ?? o.pickClient} onClose={props.onClose}>
      <label className="search wide-search">
        <Search aria-hidden="true" />
        <input
          type="search"
          value={text}
          placeholder={o.pickClientHint}
          aria-label={o.pickClient}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      <SearchNote search={search} none={t.lookup.noClient} />
      {search.rows.length > 0 && (
        <ul className="order-found">
          {search.rows.map((row) => (
            <li key={row.id}>
              <button type="button" onClick={() => props.onPick(row.id, row.name)}>
                <Plus aria-hidden="true" />
                <span>
                  <b>{nameText(row.name)}</b>
                  <small>{row.city}</small>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <SearchCut search={search} limit={PICK.clients} />
    </Modal>
  );
}
