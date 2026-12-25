import { useState } from "react";
import type { ReactNode } from "react";
import { Check, FileOutput, ReceiptText } from "lucide-react";
import { DOT } from "../format";
import { needsBuyer } from "../orders";
import { t } from "../strings";
import type { Order } from "../types";

const o = t.orders;
const b = o.onecBuyer;

export type BuyerStep = "/onec-bill" | "/onec-sale" | "/onec-buyer";
const STEPS = {
  "/onec-bill": { icon: ReceiptText, label: o.actions.onec_bill },
  "/onec-sale": { icon: FileOutput, label: o.actions.onec_sale },
  "/onec-buyer": { icon: Check, label: b.save },
};

// У клиента ТОО и ИП: на кого счёт и накладная, говорит человек (D-331). Выбор и сам документ —
// 1 нажатие. Покупатель прошлого заказа отмечен сразу, впервые не отмечен никто.
export default function BuyerForm(props: {
  order: Order;
  step: BuyerStep;
  busy: boolean;
  failed: ReactNode;
  onSave: (body: { buyer_id: number }) => void;
}) {
  const buyers = props.order.onec_buyers ?? [];
  const [id, setId] = useState(
    () => (buyers.find((row) => row.picked) ?? buyers.find((row) => row.last))?.id ?? null,
  );
  const { icon: Icon, label } = STEPS[props.step];
  const same = props.step === "/onec-buyer" && buyers.some((row) => row.picked && row.id === id);
  return (
    <>
      <p className="muted">{b.hint}</p>
      <fieldset className="checks">
        <legend>{b.list}</legend>
        {buyers.map((row) => (
          <label key={row.id} className="choice">
            <input
              type="radio"
              name="onec-buyer"
              checked={id === row.id}
              onChange={() => setId(row.id)}
            />
            <span>
              <b>{row.name}</b>
              <small>{[b.bin(row.bin), row.last && b.last].filter(Boolean).join(DOT)}</small>
            </span>
          </label>
        ))}
      </fieldset>
      {props.step === "/onec-sale" && <p className="form-hint">{o.asks.onec_sale.text}</p>}
      {props.failed}
      <div className="actions">
        <button
          className="primary compact"
          type="button"
          disabled={props.busy || id === null || same}
          onClick={() => id !== null && props.onSave({ buyer_id: id })}
        >
          <Icon aria-hidden="true" />
          {label}
        </button>
      </div>
    </>
  );
}

// На кого документы 1С этого заказа: строка в «Файлах» и кнопка смены, пока менять можно.
export function BuyerLine(props: { order: Order; onPick: () => void }) {
  const { order } = props;
  const picked = order.onec_buyers?.find((row) => row.picked);
  const may = order.actions.includes("onec_buyer");
  if (!picked && !(may && needsBuyer(order))) return null;
  return (
    <p className={picked ? "muted" : "order-note"}>
      {picked ? b.now(picked.name) : b.none}{" "}
      {may && (
        <button className="link" type="button" onClick={props.onPick}>
          {picked ? b.change : b.choose}
        </button>
      )}
    </p>
  );
}
