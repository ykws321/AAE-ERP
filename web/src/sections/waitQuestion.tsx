import { useState } from "react";
import { plainNumber } from "../format";
import { waitsOver } from "../orders";
import { t } from "../strings";
import type { ClientWait } from "../types";

const d = t.demand;

// Клиент отказался от заказа, товара или сделки: ждёт ли он товар дальше, решает человек (D-327).
// Пока он не ответил, отвечает причина отказа. Клиент ничего не ждёт — вопроса нет, и на сервер о нём
// не пишем. title — подпись над записями; без неё окно и так о них говорит.
export function useWaitQuestion(reason: string, rows: ClientWait[], title = "") {
  const [answer, setAnswer] = useState<boolean | null>(null);
  if (rows.length === 0) return { over: false, block: null, body: {} };
  const over = answer ?? waitsOver(reason);
  const block = (
    <div className="wait-question">
      {title && (
        <>
          <p>{title}</p>
          <ul className="order-facts">
            {rows.map((row) => (
              <li key={row.id} className="num">
                {d.arrivedLine(row.product, plainNumber(row.quantity), row.unit)}
              </li>
            ))}
          </ul>
        </>
      )}
      <label className="check">
        <input
          type="checkbox"
          checked={over}
          onChange={(event) => setAnswer(event.target.checked)}
        />
        {d.waitOver}
      </label>
      <p className="form-hint">{over ? d.waitOverHint : d.waitOnHint}</p>
    </div>
  );
  return { over, block, body: { drop_waits: over } };
}
