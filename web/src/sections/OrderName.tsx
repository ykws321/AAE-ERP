import { useContext } from "react";
import { OpenOrder } from "../nav";
import { t } from "../strings";

// Номер заказа — ссылка на заказ. Без раздела «Заказы» — текст.
export default function OrderName({ id, text }: { id: number; text: string }) {
  const open = useContext(OpenOrder);
  if (!open) return <>{text}</>;
  return (
    <button
      className="link client-name num"
      type="button"
      title={t.orders.title(id)}
      onClick={() => open(id)}
    >
      {text}
    </button>
  );
}
