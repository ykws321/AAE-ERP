import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Search } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import { problemText, useDebounced, usePulse, useSize } from "../hooks";
import { useViews, useStartView } from "../nav";
import { useKept } from "../place";
import { t } from "../strings";
import type { SamplePage, StockQueue } from "../types";
import { Empty, ErrorLine, ListMore, SectionHead } from "../ui";
import { ofView } from "../viewPage";
import type { OfView } from "../viewPage";
import OrderWindow from "./OrderWindow";
import { OrderCard } from "./Orders";
import { SampleCard, SampleWindow } from "./Samples";

const API = "/api/v1/stock";
const s = t.stock;
const VIEWS = ["pick", "packed", "ship", "apart", "done"] as const;
// Образцы (S44): склад выдаёт образцы по заявкам менеджеров.
const SAMPLE_VIEWS = ["requested", "issued"] as const;
type SampleView = (typeof SAMPLE_VIEWS)[number];
const SAMPLE = "samples_";
// Очереди, где заказ или заявка ждёт кладовщика: число цветное.
const WAITING = ["pick", "ship", "apart", `${SAMPLE}requested`];

function sampleView(view: string): SampleView | null {
  const key = view.startsWith(SAMPLE) ? view.slice(SAMPLE.length) : "";
  return (SAMPLE_VIEWS as readonly string[]).includes(key) ? (key as SampleView) : null;
}

// Раздел «Склад» («Сборка и отгрузка»): собрать, собрано, отгрузить, разобрать, отгружено.
export default function Stock({ me }: { me: Me }) {
  const [view, setView] = useStartView<string>("pick");
  const [text, setText] = useKept("stock.text", "");
  const query = useDebounced(text.trim());
  const [data, setData] = useState<(OfView<StockQueue> & { query: string }) | null>(null);
  const [error, setError] = useState("");
  // Заказы и образцы читают 2 запроса: ответ одного не гасит отказ другого (T62, круг 123).
  const [samplesError, setSamplesError] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [turn, setTurn] = useState(0);
  usePulse(() => setTurn((value) => value + 1));
  const retry = () => {
    setError("");
    setSamplesError("");
    setTurn((value) => value + 1);
  };
  const ask = useRef(0);
  const issues = me.actions.includes("samples.issue");
  const wanted = sampleView(view);
  const [samples, setSamples] = useState<OfView<SamplePage> | null>(null);
  const [openSample, setOpenSample] = useState<number | null>(null);

  useViews(
    [
      // «Разобрать» бывает редко: без таких коробок её в ряду нет (D-307).
      ...VIEWS.filter((key) => key !== "apart" || view === key || data?.counts[key]).map((key) => ({
        key: key as string,
        label: s.views[key],
        count: data ? (data.counts[key] ?? 0) : null,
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

  const [size, more] = useSize(`${view}|${query}`);
  const load = useCallback(
    () =>
      getJson<StockQueue>(`${API}/orders`, {
        view: wanted ? "pick" : view,
        q: query,
        limit: size,
      }),
    [view, wanted, query, size],
  );

  // Ответ старого запроса не перекрывает новый: номер запроса растёт.
  useEffect(() => {
    const mine = ++ask.current;
    load()
      .then((page) => {
        if (mine !== ask.current) return;
        setData({ ...page, view, query });
        setError("");
      })
      .catch((problem) => mine === ask.current && setError(problemText(problem)));
  }, [load, turn, view, query]);

  // Заявки на образцы: счётчики видны во всех видах склада.
  useEffect(() => {
    if (!issues) return;
    let active = true;
    const asked = wanted ?? "requested";
    getJson<SamplePage>(`${API}/samples`, { view: asked, limit: size })
      .then((page) => {
        if (!active) return;
        setSamples({ ...page, view: asked });
        setSamplesError("");
      })
      .catch((problem) => active && setSamplesError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [issues, wanted, size, turn]);

  const shownSamples = wanted ? ofView(samples, wanted) : null;
  const shownOrders = ofView(data, view);
  return (
    <>
      <SectionHead
        hint={wanted ? s.sampleHints[wanted] : s.hints[view as (typeof VIEWS)[number]]}
      />
      {wanted && !shownSamples && !samplesError && <p className="muted loading">{t.loading}</p>}
      {wanted && shownSamples && shownSamples.items.length === 0 && (
        <Empty title={s.sampleEmpty[wanted]} />
      )}
      {wanted && shownSamples && shownSamples.items.length > 0 && (
        <div className="order-attention">
          {shownSamples.items.map((row) => (
            <SampleCard key={row.id} row={row} store onOpen={() => setOpenSample(row.id)} />
          ))}
        </div>
      )}
      {shownSamples && (
        <ListMore
          shown={shownSamples.items.length}
          total={shownSamples.total}
          size={size}
          onMore={more}
          error={samplesError}
          onRetry={retry}
        />
      )}
      {openSample !== null && samples && (
        <SampleWindow
          key={openSample}
          me={me}
          sampleId={openSample}
          sample={samples.items.find((row) => row.id === openSample)}
          store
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
          view={view}
          data={shownOrders}
          error={error}
          retry={retry}
          onOpen={setOpen}
        >
          {shownOrders && (
            <ListMore
              shown={shownOrders.items.length}
              total={shownOrders.counts[view] ?? 0}
              size={size}
              onMore={more}
              error={error}
              onRetry={retry}
            />
          )}
        </StockOrders>
      )}
      {wanted && samplesError && <ErrorLine text={samplesError} onRetry={retry} />}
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
  view: string;
  // query — поиск, на который пришёл этот ответ: новый поиск ещё в пути.
  data: (StockQueue & { query: string }) | null;
  error: string;
  retry: () => void;
  onOpen: (id: number) => void;
  // Конец списка: «Показать ещё».
  children: ReactNode;
}) {
  const { data, error, view } = props;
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
      {!data && !error && <p className="muted loading">{t.loading}</p>}
      {data && data.items.length === 0 && (
        <Empty
          title={data.query ? t.orders.nothingFound : s.empty[view as (typeof VIEWS)[number]]}
        />
      )}
      {data && data.items.length > 0 && (
        <div className="order-attention">
          {data.items.map((row) => (
            <OrderCard key={row.id} row={row} onOpen={() => props.onOpen(row.id)} />
          ))}
        </div>
      )}
      {props.children}
    </>
  );
}
