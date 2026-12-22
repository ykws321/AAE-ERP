import { useEffect, useState } from "react";
import { getJson } from "../api";
import type { Me } from "../api";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { Client } from "../types";
import { ErrorLine, Modal } from "../ui";
import ClientCard from "./ClientCard";

// Карточка клиента поверх раздела (T62): раздел под ней остаётся на своём месте.
export default function ClientWindow(props: { me: Me; clientId: number; onClose: () => void }) {
  const { me, clientId, onClose } = props;
  const [client, setClient] = useState<Client | null>(null);
  const [error, setError] = useState("");
  const [turn, setTurn] = useState(0);

  useEffect(() => {
    let active = true;
    getJson<Client>(`/api/v1/clients/${clientId}`)
      .then((data) => {
        if (!active) return;
        setClient(data);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [clientId, turn]);

  if (!client) {
    return (
      <Modal title={t.chat.profileTitle} onClose={onClose}>
        {error ? (
          <ErrorLine text={error} onRetry={() => setTurn((value) => value + 1)} />
        ) : (
          <p className="muted loading">{t.loading}</p>
        )}
      </Modal>
    );
  }
  return (
    <ClientCard
      me={me}
      client={client}
      canEdit={me.actions.includes("clients.edit")}
      canUndo={me.actions.includes("clients.merge")}
      onChange={setClient}
      onClose={onClose}
    />
  );
}
