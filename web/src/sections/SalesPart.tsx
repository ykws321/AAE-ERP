import { useEffect, useState } from "react";
import { getJson } from "../api";
import { formatDate, formatMoney } from "../format";
import { linesText, yearText } from "../history";
import { problemText, useAgain } from "../hooks";
import { t } from "../strings";
import type { ClientHistory } from "../types";
import { ErrorLine, Reading } from "../ui";

const h = t.orders.sales1c;

// Продажи 1С клиента за всё время (S06): итоги по годам, документы страницами по 20.
export default function SalesPart(props: { clientId: number }) {
  const url = `/api/v1/orders/clients/${props.clientId}/sales`;
  const [data, setData] = useState<ClientHistory | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let active = true;
    getJson<ClientHistory>(url)
      .then((answer) => active && setData(answer))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [url, again]);

  async function more() {
    if (!data) return;
    setBusy(true);
    setError("");
    try {
      const next = await getJson<ClientHistory>(`${url}?offset=${data.rows.length}`);
      // Обмен с 1С добавил или убрал продажу: место страницы сдвинулось, история читается заново.
      if (next.count === data.count) setData({ ...next, rows: [...data.rows, ...next.rows] });
      else setData(await getJson<ClientHistory>(url));
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  if (!data) {
    return (
      <section className="card-part">
        <h3>{h.title}</h3>
        <Reading error={error} onRetry={retry} />
      </section>
    );
  }
  return (
    <section className="card-part sales-part">
      <h3>{h.title}</h3>
      {data.count === 0 ? (
        <p className="muted">{data.linked ? h.empty : h.notLinked}</p>
      ) : (
        <>
          <ul className="sales-years">
            {data.years.map((year) => (
              <li key={year.year} className="num">
                {yearText(year)}
              </li>
            ))}
          </ul>
          <ul className="sales-list">
            {data.rows.map((row) => (
              <li key={row.id}>
                <span className="sales-head">
                  <span>
                    {h.doc(
                      row.kind === "return" ? h.returned : h.sale,
                      row.number,
                      formatDate(row.day),
                    )}
                  </span>
                  <b className="num">{h.money(formatMoney(row.total))}</b>
                </span>
                {row.lines.length > 0 && <small>{linesText(row.lines)}</small>}
              </li>
            ))}
          </ul>
          {data.more && (
            <button type="button" className="ghost" disabled={busy} onClick={() => void more()}>
              {h.more}
            </button>
          )}
        </>
      )}
      {error && <ErrorLine text={error} />}
    </section>
  );
}
