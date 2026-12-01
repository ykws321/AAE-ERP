import { useCallback, useEffect, useRef, useState } from "react";
import { Search } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import { problemText, useDebounced } from "../hooks";
import { useViews } from "../nav";
import { t } from "../strings";
import type { StockQueue } from "../types";
import { Empty, ErrorLine } from "../ui";
import OrderWindow from "./OrderWindow";
import { OrderCard } from "./Orders";

const API = "/api/v1/stock";
const s = t.stock;
const VIEWS = ["pick", "packed", "ship", "done"] as const;
// Очереди, где заказ ждёт кладовщика: число цветное.
const WAITING = ["pick", "ship"];

// Раздел «Склад» («Сборка и отгрузка»): собрать, собрано, отгрузить, отгружено.
export default function Stock({ me }: { me: Me }) {
  const [view, setView] = useState<string>("pick");
  const [text, setText] = useState("");
  const query = useDebounced(text.trim());
  const [data, setData] = useState<StockQueue | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [turn, setTurn] = useState(0);
  const ask = useRef(0);

  useViews(
    VIEWS.map((key) => ({
      key,
      label: s.views[key],
      count: data ? data.counts[key] : null,
      alarm: WAITING.includes(key),
    })),
    view,
    setView,
  );

  const load = useCallback(
    () => getJson<StockQueue>(`${API}/orders`, { view, q: query }),
    [view, query],
  );

  // Ответ старого запроса не перекрывает новый: номер запроса растёт.
  useEffect(() => {
    const mine = ++ask.current;
    load()
      .then((page) => {
        if (mine !== ask.current) return;
        setData(page);
        setError("");
      })
      .catch((problem) => mine === ask.current && setError(problemText(problem)));
  }, [load, turn]);

  return (
    <>
      <div className="section-head">
        <h1>{t.menu.stock}</h1>
      </div>
      <p className="muted hint-line">{s.hints[view as (typeof VIEWS)[number]]}</p>
      <div className="toolbar">
        <label className="search">
          <Search aria-hidden="true" />
          <input
            type="search"
            value={text}
            placeholder={t.orders.searchPlaceholder}
            aria-label={t.orders.searchLabel}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
      </div>
      {error && <ErrorLine text={error} onRetry={() => setTurn((value) => value + 1)} />}
      {!data && !error && <p className="muted">{t.loading}</p>}
      {data && data.items.length === 0 && (
        <Empty title={s.empty[view as (typeof VIEWS)[number]]} hint={query ? s.emptySearch : ""} />
      )}
      {data && data.items.length > 0 && (
        <div className="order-attention">
          {data.items.map((row) => (
            <OrderCard key={row.id} row={row} onOpen={() => setOpen(row.id)} />
          ))}
        </div>
      )}
      <p className="muted stock-note">{s.stockNote}</p>
      {open !== null && (
        <OrderWindow
          key={open}
          me={me}
          orderId={open}
          onClose={() => {
            setOpen(null);
            setTurn((value) => value + 1);
          }}
        />
      )}
    </>
  );
}
