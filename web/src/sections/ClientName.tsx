import { useContext } from "react";
import { nameText } from "../dialogName";
import { OpenClient } from "../nav";
import { t } from "../strings";

// Имя клиента — ссылка на его карточку. Без раздела «Клиенты» или без карточки — текст.
export default function ClientName({ id, name }: { id: number | null; name: string }) {
  const open = useContext(OpenClient);
  if (!open || id === null) return <>{nameText(name)}</>;
  return (
    <button
      className="link client-name"
      type="button"
      title={t.clients.openCard}
      onClick={() => open(id)}
    >
      {nameText(name)}
    </button>
  );
}
