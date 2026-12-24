import { useState } from "react";
import type { ReactNode } from "react";
import { Check, X } from "lucide-react";
import { formatQty, plainNumber } from "../format";
import { hasPapers, lessPlan, money } from "../orders";
import { t } from "../strings";
import type { Order, OrderLine } from "../types";

const r = t.orders.reduce;

// Отгрузить меньше, чем заказали (D-304). Форма до нажатия говорит, что станет с суммой,
// документами, оплатой и сборкой: шаг меняет работу бухгалтера и склада.
export default function ReduceForm(props: {
  order: Order;
  line: OrderLine;
  busy: boolean;
  failed: ReactNode;
  onSave: (body: object) => Promise<void>;
}) {
  const { order, line } = props;
  // Товара нет — отгрузить нечего, и клиент обычно ждёт. Иначе количество вводит человек.
  const [text, setText] = useState(line.missing ? "0" : "");
  // 1С сменила единицу: число строки в прежней, и ждать остаток в ней нельзя.
  const canWait = !line.unit_now;
  const [wait, setWait] = useState(line.missing && canWait);
  const alone = order.lines_items.length === 1;
  const plan = lessPlan(order, line, text);
  // Склад считает упаковками, а поле — в единице 1С: рядом стоит перевод.
  const packs =
    plan && !plan.none && plan.packs !== null
      ? plan.packs
        ? t.orders.packsLine(
            plainNumber(plan.packs),
            line.pack_label,
            plainNumber(plan.left),
            line.unit,
          )
        : r.partPack(line.pack_label)
      : "";
  const facts = plan
    ? [
        hasPapers(order) && r.docs,
        order.paid_at && Number(plan.cut) > 0 && r.paid(money(plan.cut)),
        order.packed_at && r.packed,
        r.more,
      ].filter((item): item is string => Boolean(item))
    : [];
  return (
    <form
      className="form"
      onSubmit={(event) => {
        event.preventDefault();
        if (plan) void props.onSave({ line_id: line.id, quantity: plan.left, wait });
      }}
    >
      <p>
        <b>{line.name}</b> <span className="muted">{line.code}</span>
      </p>
      <p className="muted num">{r.now(formatQty(line.quantity, line.unit))}</p>
      <label className="field">
        <span>{r.field(line.unit)}</span>
        <input
          className="num"
          inputMode="decimal"
          autoComplete="off"
          required
          placeholder={plainNumber(line.quantity)}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        <small>{packs || (alone ? t.errors.last_line : r.zero)}</small>
      </label>
      {canWait && (
        <label className="check">
          <input
            type="checkbox"
            checked={wait}
            onChange={(event) => setWait(event.target.checked)}
          />
          <span>
            {plan ? r.waitQty(formatQty(plan.rest, line.unit)) : r.wait}
            <small>{r.waitHint}</small>
          </span>
        </label>
      )}
      {plan && order.total !== null && (
        <p>
          <b className="num">{r.total(money(plan.total))}</b>
        </p>
      )}
      {facts.length > 0 && (
        <ul className="order-facts">
          {facts.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
      {props.failed}
      <div className="actions">
        <button className="primary compact" type="submit" disabled={props.busy || !plan}>
          {plan?.none ? <X aria-hidden="true" /> : <Check aria-hidden="true" />}
          {props.busy ? t.saving : plan?.none ? r.remove : t.orders.actions.reduce}
        </button>
      </div>
    </form>
  );
}
