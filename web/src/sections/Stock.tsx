import { useCallback, useEffect, useRef, useState } from "react";
import { Search } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import { problemText, useDebounced } from "../hooks";
import { useViews } from "../nav";
import { t } from "../strings";
import type { SamplePage, StockQueue } from "../types";
import { Empty, ErrorLine, PageTitle } from "../ui";
import OrderWindow from "./OrderWindow";
import { OrderCard } from "./Orders";
import { SampleCard, SampleWindow } from "./Samples";

const API = "/api/v1/stock";
const s = t.stock;
const VIEWS = ["pick", "packed", "ship", "done"] as const;
// Образцы (S44): склад выдаёт образцы по заявкам менеджеров.
const SAMPLE_VIEWS = ["requested", "issued"] as const;
type SampleView = (typeof SAMPLE_VIEWS)[number];
const SAMPLE = "samples_";
// Очереди, где заказ или заявка ждёт кладовщика: число цветное.
const WAITING = ["pick", "ship", `${SAMPLE}requested`];

function sampleView(view: string): SampleView | null {
  const key = view.startsWith(SAMPLE) ? view.slice(SAMPLE.length) : "";
  return (SAMPLE_VIEWS as readonly string[]).includes(key) ? (key as SampleView) : null;
}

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
  const issues = me.actions.includes("samples.issue");
  const wanted = sampleView(view);
  const [samples, setSamples] = useState<SamplePage | null>(null);
  const [openSample, setOpenSample] = useState<number | null>(null);

  useViews(
    [
      ...VIEWS.map((key) => ({
        key: key as string,
        label: s.views[key],
        count: data ? data.counts[key] : null,
        alarm: WAITING.includes(key),
      })),
      ...(issues
        ? SAMPLE_VIEWS.map((key) => ({
            key: `${SAMPLE}${key}`,
            label: s.sampleViews[key],
            count: samples ? samples.counts[key] : null,
            alarm: WAITING.includes(`${SAMPLE}${key}`),
          }))
        : []),
    ],
    view,
    setView,
  );

  const load = useCallback(
    () => getJson<StockQueue>(`${API}/orders`, { view: wanted ? "pick" : view, q: query }),
    [view, wanted, query],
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

  // Заявки на образцы: счётчики видны во всех видах склада.
  useEffect(() => {
    if (!issues) return;
    let active = true;
    getJson<SamplePage>(`${API}/samples`, { view: wanted ?? "requested" })
      .then((page) => active && setSamples(page))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [issues, wanted, turn]);

  return (
    <>
      <div className="section-head">
        <PageTitle />
      </div>
      <p className="muted hint-line">
        {wanted ? s.sampleHints[wanted] : s.hints[view as (typeof VIEWS)[number]]}
      </p>
      {wanted && samples && samples.items.length === 0 && <Empty title={s.sampleEmpty[wanted]} />}
      {wanted && samples && samples.items.length > 0 && (
        <div className="order-attention">
          {samples.items.map((row) => (
            <SampleCard key={row.id} row={row} onOpen={() => setOpenSample(row.id)} />
          ))}
        </div>
      )}
      {openSample !== null && samples && (
        <SampleWindow
          key={openSample}
          me={me}
          sampleId={openSample}
          sample={samples.items.find((row) => row.id === openSample)}
          issuePath={`${API}/samples/${openSample}/issue`}
          onClose={(changed) => {
            setOpenSample(null);
            if (changed) setTurn((value) => value + 1);
          }}
        />
      )}
      {!wanted && (
        <StockOrders
          text={text}
          setText={setText}
          query={query}
          view={view}
          data={data}
          error={error}
          retry={() => setTurn((value) => value + 1)}
          onOpen={setOpen}
        />
      )}
      {wanted && error && <ErrorLine text={error} onRetry={() => setTurn((value) => value + 1)} />}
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

// Очередь заказов склада: поиск и карточки заказов.
function StockOrders(props: {
  text: string;
  setText: (value: string) => void;
  query: string;
  view: string;
  data: StockQueue | null;
  error: string;
  retry: () => void;
  onOpen: (id: number) => void;
}) {
  const { data, error, query, view } = props;
  return (
    <>
      <div className="toolbar">
        <label className="search">
          <Search aria-hidden="true" />
          <input
            type="search"
            value={props.text}
            placeholder={t.orders.searchPlaceholder}
            aria-label={t.orders.searchLabel}
            onChange={(event) => props.setText(event.target.value)}
          />
        </label>
      </div>
      {error && <ErrorLine text={error} onRetry={props.retry} />}
      {!data && !error && <p className="muted">{t.loading}</p>}
      {data && data.items.length === 0 && (
        <Empty title={s.empty[view as (typeof VIEWS)[number]]} hint={query ? s.emptySearch : ""} />
      )}
      {data && data.items.length > 0 && (
        <div className="order-attention">
          {data.items.map((row) => (
            <OrderCard key={row.id} row={row} onOpen={() => props.onOpen(row.id)} />
          ))}
        </div>
      )}
    </>
  );
}
