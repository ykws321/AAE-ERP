import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import { dialogName } from "../dialogName";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { ChatDialog, Client } from "../types";
import { ErrorLine } from "../ui";
import ClientCard from "./ClientCard";
import PhoneLink from "./PhoneLink";

// Карточка клиента справа от ленты (S62). Диалог без карточки: номер и канал.
// Родитель ставит key={client_id}: другой клиент — новая панель без старых данных.
export default function ClientPanel(props: { me: Me; dialog: ChatDialog; onClose: () => void }) {
  const { dialog, me } = props;
  const [client, setClient] = useState<Client | null>(null);
  const [error, setError] = useState("");
  const [turn, setTurn] = useState(0);

  useEffect(() => {
    if (!dialog.client_id) return;
    let active = true;
    getJson<Client>(`/api/v1/clients/${dialog.client_id}`)
      .then((data) => {
        if (!active) return;
        setClient(data);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [dialog.client_id, turn]);

  if (dialog.client_id && client) {
    return (
      <ClientCard
        frame="panel"
        me={me}
        client={client}
        called={dialogName(dialog)}
        canEdit={me.actions.includes("clients.edit")}
        canUndo={me.actions.includes("clients.merge")}
        onChange={setClient}
        onClose={props.onClose}
      />
    );
  }
  return (
    <aside className="client-panel" aria-label={t.chat.profileTitle}>
      <header className="panel-head">
        <h2>{t.chat.profileTitle}</h2>
        <button
          className="icon-button"
          type="button"
          aria-label={t.chat.profileHide}
          title={t.chat.profileHide}
          onClick={props.onClose}
        >
          <X aria-hidden="true" />
        </button>
      </header>
      <div className="panel-body">
        {error && <ErrorLine text={error} onRetry={() => setTurn((value) => value + 1)} />}
        {!error && dialog.client_id && <p className="muted loading">{t.loading}</p>}
        {!dialog.client_id && (
          <>
            <p className="muted">{t.chat.profileNoCard}</p>
            <dl className="facts">
              <div>
                <dt>{t.chat.profilePhone}</dt>
                <dd>
                  <PhoneLink phone={dialog.phone || dialog.address} />
                </dd>
              </div>
              <div>
                <dt>{t.chat.profileChannel}</dt>
                <dd>{dialog.channel}</dd>
              </div>
            </dl>
          </>
        )}
      </div>
    </aside>
  );
}
