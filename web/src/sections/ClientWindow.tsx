import { useEffect, useState } from "react";
import { getJson } from "../api";
import type { Me } from "../api";
import { cardFault, useAgain } from "../hooks";
import type { Client } from "../types";
import { Reading } from "../ui";
import ClientCard from "./ClientCard";

// Карточка клиента поверх раздела (T62): раздел под ней остаётся на своём месте.
export default function ClientWindow(props: { me: Me; clientId: number; onClose: () => void }) {
  const { me, clientId, onClose } = props;
  const [client, setClient] = useState<Client | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let active = true;
    getJson<Client>(`/api/v1/clients/${clientId}`)
      .then((data) => {
        if (!active) return;
        setClient(data);
        setError("");
      })
      .catch((problem) => active && setError(cardFault(problem)));
    return () => {
      active = false;
    };
  }, [clientId, again]);

  return (
    <ClientCard
      me={me}
      client={client}
      card={{ kind: "client", id: clientId }}
      reading={<Reading error={error} onRetry={retry} />}
      canEdit={me.actions.includes("clients.edit")}
      canUndo={me.actions.includes("clients.merge")}
      onChange={setClient}
      onClose={onClose}
    />
  );
}
