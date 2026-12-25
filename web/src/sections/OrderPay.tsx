import { useEffect, useState } from "react";
import { getJson } from "../api";
import { problemText, useAgain } from "../hooks";
import { onecPayText, stateText, stateTone, whoText } from "../paycheck";
import { t } from "../strings";
import type { OrderPay as Found } from "../types";
import { OnecLate, Reading } from "../ui";

const p = t.payments;

// Окно заказа (T35): что CRM знает об оплате заказа — отметка проверки оплат и оплаты 1С.
// Бухгалтер отмечает оплату, не ища её в 1С.
export default function OrderPay(props: { orderId: number }) {
  const [found, setFound] = useState<Found | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let live = true;
    getJson<Found>(`/api/v1/payments/order/${props.orderId}`)
      .then((answer) => live && setFound(answer))
      .catch((problem) => live && setError(problemText(problem)));
    return () => {
      live = false;
    };
  }, [props.orderId, again]);

  if (!found) return <Reading error={error} onRetry={retry} />;
  const { check, payments } = found;
  const who = check ? whoText(check) : "";
  return (
    <div className="order-pay">
      <p className="order-pay-title">{p.orderPay}</p>
      {check?.state !== "paid" && <OnecLate what="payments" />}
      {check && (
        <p className="pay-state">
          <span className={`badge pay-${stateTone(check)}`}>{stateText(check)}</span>
          {who && <small>{who}</small>}
        </p>
      )}
      {payments.map((pay) => (
        <p key={`${pay.kind}-${pay.number}-${pay.day}`} className="num">
          {onecPayText(pay)}
        </p>
      ))}
      {check?.hint && check.state !== "paid" && <p className="pay-hint">{p.found(check.hint)}</p>}
      {payments.length === 0 && !check?.hint && !check?.nothing_due && (
        <p className="muted">{p.orderPayNone}</p>
      )}
    </div>
  );
}
