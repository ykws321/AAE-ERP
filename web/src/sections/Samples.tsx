import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Plus, Search, X } from "lucide-react";
import { askFirst } from "../ask";
import { getJson, postJson } from "../api";
import type { Me } from "../api";
import { now } from "../clock";
import { DOT, cleanNumber, formatDate, formatPack, momentFact } from "../format";
import {
  afterMove,
  freshText,
  problemText,
  useAgain,
  usePulse,
  useSearch,
  useSize,
  PICK,
  pickProducts,
} from "../hooks";
import { useViews, useStartView } from "../nav";
import { t } from "../strings";
import { windowSaved } from "../typed";
import type { ProductRef, SamplePage, SampleRequest } from "../types";
import {
  Empty,
  ErrorLine,
  FaultLine,
  ListMore,
  LongText,
  Modal,
  NoteLine,
  Reading,
  SearchNote,
  SectionHead,
  TextField,
  SearchCut,
} from "../ui";
import { ofView } from "../viewPage";
import type { OfView } from "../viewPage";
import type { Fault, Note } from "../ui";
import ClientName from "./ClientName";
import DealWindow from "./DealWindow";
import { nameText } from "../dialogName";

const API = "/api/v1/samples";
// Раздела «Образцы» у склада нет: он читает и выдаёт заявки по своим адресам.
const STORE = "/api/v1/stock/samples";
const s = t.samples;
const VIEWS = ["requested", "issued", "done", "cancelled"] as const;
type View = (typeof VIEWS)[number];
// Виды, где заявка ждёт человека: число цветное.
const WAITING = ["requested", "issued"];

const feedbackLate = (row: SampleRequest) =>
  !row.deal_closed && !!row.feedback_due && new Date(row.feedback_due) < now();

// До какого дня менеджер узнаёт отзыв. День прошёл — красным.
function Feedback({ row }: { row: SampleRequest }) {
  if (!row.feedback_due) return null;
  return (
    <small className={feedbackLate(row) ? "late num" : "num"}>
      {row.deal_closed ? s.dealClosed : s.feedbackDue(formatDate(row.feedback_due))}
    </small>
  );
}

// Карточка заявки в списке: клиент, номер, состояние, товары. Цен нет.
// В окне сделки клиент один и тот же: карточка называет только заявку.
// Отзыв узнаёт менеджер: складу его срок не показываем.
export function SampleCard(props: {
  row: SampleRequest;
  onOpen: () => void;
  inDeal?: boolean;
  store?: boolean;
}) {
  const { row } = props;
  return (
    <button className="deal-card order-card" type="button" onClick={props.onOpen}>
      <span className="order-card-top">
        {props.inDeal ? (
          <b className="num">{s.title(row.id)}</b>
        ) : (
          <b>{nameText(row.client.name)}</b>
        )}
        {!props.inDeal && <span className="num">{s.short(row.id)}</span>}
      </span>
      <span className="badge">{s.status[row.status]}</span>
      {row.status === "requested" && row.lines.some((line) => line.missing) && (
        <span className="badge status-refused">{s.missingMark}</span>
      )}
      {!props.store && <Feedback row={row} />}
      <small>
        {row.lines
          .map((line) => `${line.name}\u00a0—\u00a0${formatPack(line.quantity, line.unit)}`)
          .join("; ")}
      </small>
      <small>
        {[row.owner, momentFact(s.issuedAt, row.issued_at) || momentFact(s.created, row.created_at)]
          .filter(Boolean)
          .join(DOT)}
      </small>
    </button>
  );
}

// Окно заявки: товары, заметки, отзыв клиента. Кнопки — по правам сотрудника.
export function SampleWindow(props: {
  me: Me;
  sampleId: number;
  // Склад не видит раздел «Образцы»: окно получает заявку из своей очереди и работает по адресам
  // склада.
  sample?: SampleRequest;
  store?: boolean;
  // Заявка открывает свою сделку поверх себя. В окне самой сделки не нужно.
  openDeal?: boolean;
  onClose: (changed: boolean) => void;
}) {
  const can = (action: string) => props.me.actions.includes(action);
  const store = props.store === true;
  const home = `${store ? STORE : API}/${props.sampleId}`;
  const [fixing, setFixing] = useState(false);
  const [item, setItem] = useState<SampleRequest | null>(props.sample ?? null);
  // Отменённую заявку технолог не дополняет: без заметки части «Заметка технолога» нет.
  const writesTech = can("samples.tech") && item?.status !== "cancelled";
  const [tech, setTech] = useState(props.sample?.tech_note ?? "");
  const [result, setResult] = useState("");
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [fault, setFault] = useState<Fault>(null);
  const [again, retry] = useAgain(setError);
  const [note, setNote] = useState<Note>(null);
  const [changed, setChanged] = useState(false);
  // Сделка встаёт поверх заявки: «Назад» возвращает к заявке, набранное в ней на месте (T62).
  const [deal, setDeal] = useState<number | null>(null);
  const read = useRef(false);

  useEffect(() => {
    if (props.sample) return;
    let active = true;
    getJson<SampleRequest>(home)
      .then((data) => {
        if (!active) return;
        setItem(data);
        if (!read.current) setTech(data.tech_note);
        read.current = true;
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [home, props.sample, again]);

  async function run(at: string, path: string, body: object, done: string, form?: Element) {
    setBusy(true);
    setFault(null);
    setNote(null);
    try {
      const next = await postJson<SampleRequest>(path, body);
      setItem(next);
      // Итог и выдача не стирают набранную заметку технолога (D-210).
      if (at === "tech") setTech(next.tech_note);
      if (form) windowSaved(form);
      setChanged(true);
      setNote({ ok: true, text: done });
      return true;
    } catch (problem) {
      const fresh = await afterMove(problem, () => getJson<SampleRequest>(home));
      if (fresh) {
        setItem(fresh);
        setTech(fresh.tech_note);
        setChanged(true);
        setNote({ ok: false, text: freshText(problem) });
      } else setFault({ at, text: problemText(problem) });
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function saveResult(event: FormEvent) {
    event.preventDefault();
    if (!result) {
      setNote(null);
      setFault({ at: "result", text: t.errors.bad_result });
      return;
    }
    // Отказ: форма остаётся открытой, строка ошибки стоит в ней.
    if (await run("result", `${home}/answer`, { result, note: answer }, t.saved)) setFixing(false);
  }

  const gone = item?.lines.filter((line) => line.missing) ?? [];
  const asks = !store && can("samples.result");
  const writes = asks && (item?.status === "issued" || (item?.status === "done" && fixing));
  return (
    <>
      <Modal title={s.title(props.sampleId)} onClose={() => props.onClose(changed)} wide>
        {!item && <Reading error={error} onRetry={retry} />}
        {item && (
          <>
            <section className="card-part">
              <p className="card-line">
                <b>
                  <ClientName id={item.client.id} name={item.client.name} />
                </b>
                <span className="badge">{s.status[item.status]}</span>
                {props.openDeal && item.deal_id !== null && (
                  <button className="link" type="button" onClick={() => setDeal(item.deal_id)}>
                    {s.openDeal}
                  </button>
                )}
              </p>
              <ul className="sample-lines">
                {item.lines.map((line) => (
                  <li key={line.product_id}>
                    <span>
                      {line.name}
                      {line.missing && (
                        <small className="late">
                          {item.status === "requested" ? s.missingLine : s.notIssued}
                        </small>
                      )}
                      {store && item.status === "requested" && (
                        <button
                          className="link"
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void run(
                              "issue",
                              `${home}/missing`,
                              { product_id: line.product_id, missing: !line.missing },
                              line.missing ? s.foundDone : s.missingDone,
                            )
                          }
                        >
                          {line.missing ? s.found : s.missing}
                        </button>
                      )}
                    </span>
                    <b className="num">{formatPack(line.quantity, line.unit)}</b>
                  </li>
                ))}
              </ul>
              {item.note && (
                <p className="lines">
                  {s.note}: {item.note}
                </p>
              )}
              {!store && <Feedback row={item} />}
              <p className="muted num">
                {[
                  `${s.owner}: ${item.owner}`,
                  momentFact(s.created, item.created_at),
                  momentFact(s.issuedAt, item.issued_at),
                  momentFact(s.doneAt, item.done_at),
                ]
                  .filter(Boolean)
                  .join(DOT)}
              </p>
            </section>
            {/* Перед шагом: под полосой кнопок у края окна строку не видно (T62, круг 74). */}
            <NoteLine note={note} />
            {!store && item.status === "requested" && gone.length > 0 && (
              <p className="form-hint">{s.missingHint}</p>
            )}
            {store && (
              <>
                <FaultLine fault={fault} at="issue" />
                {item.status === "requested" && gone.length === item.lines.length && (
                  <p className="form-hint">{s.nothing}</p>
                )}
                <div className="actions">
                  {item.status === "issued" && (
                    <button
                      className="ghost"
                      type="button"
                      disabled={busy}
                      onClick={() => void run("issue", `${home}/back`, {}, s.backDone)}
                    >
                      {s.back}
                    </button>
                  )}
                  {item.status === "requested" && gone.length < item.lines.length && (
                    <button
                      className="primary"
                      type="button"
                      disabled={busy}
                      onClick={() => void run("issue", `${home}/issue`, {}, s.issueDone)}
                    >
                      {s.issue}
                    </button>
                  )}
                </div>
              </>
            )}
            {/* Склад выдаёт образцы, отзыв клиента — не его дело. При правке отзыв стоит в форме. */}
            {item.status === "done" && !store && !fixing && (
              <section className="card-part">
                <h3>{s.result}</h3>
                <p>
                  <b>{s.results[item.result]}</b>
                </p>
                {item.result_note && <p className="lines">{item.result_note}</p>}
                {!item.deal_closed && s.next[item.result] && (
                  <p className="form-hint">{s.next[item.result]}</p>
                )}
                {asks && (
                  <div className="actions">
                    <button
                      className="ghost"
                      type="button"
                      onClick={() => {
                        setResult(item.result);
                        setAnswer(item.result_note);
                        setFixing(true);
                      }}
                    >
                      {s.fixResult}
                    </button>
                  </div>
                )}
              </section>
            )}
            {!store && (item.tech_note || writesTech) && (
              <section className="card-part">
                <h3>{s.techNote}</h3>
                {writesTech ? (
                  <form
                    className="form"
                    onSubmit={(event) => {
                      event.preventDefault();
                      const path = `${API}/${item.id}/tech-note`;
                      void run("tech", path, { note: tech }, t.saved, event.currentTarget);
                    }}
                  >
                    <label className="field">
                      {s.techHint}
                      <LongText
                        rows={3}
                        limit={1000}
                        value={tech}
                        onChange={(e) => setTech(e.target.value)}
                      />
                    </label>
                    <FaultLine fault={fault} at="tech" />
                    <div className="actions">
                      <button className="ghost" type="submit" disabled={busy}>
                        {s.saveTech}
                      </button>
                    </div>
                  </form>
                ) : (
                  <p className="lines">{item.tech_note}</p>
                )}
              </section>
            )}
            {writes && (
              <section className="card-part step">
                <form className="form" onSubmit={saveResult}>
                  <fieldset className="checks">
                    <legend>{s.result}</legend>
                    {Object.entries(s.results).map(([key, label]) => (
                      <label key={key}>
                        <input
                          type="radio"
                          name="sample-result"
                          value={key}
                          checked={result === key}
                          onChange={() => setResult(key)}
                        />
                        {label}
                      </label>
                    ))}
                  </fieldset>
                  <TextField label={s.resultNote} value={answer} onChange={setAnswer} />
                  <FaultLine fault={fault} at="result" />
                  <div className="actions">
                    <button className="primary" type="submit" disabled={busy}>
                      {s.saveResult}
                    </button>
                  </div>
                </form>
              </section>
            )}
            {!store && item.status === "requested" && can("samples.request") && (
              <>
                <FaultLine fault={fault} at="cancel" />
                <div className="actions">
                  <button
                    className="ghost danger"
                    type="button"
                    disabled={busy}
                    onClick={async () => {
                      if (await askFirst(s.cancelAsk)) {
                        void run("cancel", `${API}/${item.id}/cancel`, {}, s.status.cancelled);
                      }
                    }}
                  >
                    {s.cancel}
                  </button>
                </div>
              </>
            )}
          </>
        )}
      </Modal>
      {deal !== null && (
        <DealWindow
          me={props.me}
          dealId={deal}
          onClose={() => {
            setDeal(null);
            setChanged(true);
            retry();
          }}
        />
      )}
    </>
  );
}

type Line = { product: ProductRef; quantity: string };

// Новая заявка на образцы из сделки: товары, количество, заметка для склада.
export function SampleForm(props: { dealId: number; onClose: (changed: boolean) => void }) {
  const [lines, setLines] = useState<Line[]>([]);
  const [text, setText] = useState("");
  const search = useSearch<ProductRef>(text, pickProducts);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function send(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await postJson(API, {
        deal_id: props.dealId,
        note,
        lines: lines.map((line) => ({
          product_id: line.product.id,
          quantity: cleanNumber(line.quantity),
        })),
      });
      props.onClose(true);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const picked = new Set(lines.map((line) => line.product.id));
  const offer = search.rows.filter((row) => !picked.has(row.id));
  return (
    <Modal
      title={s.newTitle}
      onClose={() => props.onClose(false)}
      wide
      sticky
      unsaved={lines.length > 0}
    >
      <form className="form" onSubmit={send}>
        <b>{s.goods}</b>
        {lines.length > 0 && (
          <ul className="sample-lines">
            {lines.map((line, index) => (
              <li key={line.product.id}>
                <span>{line.product.name}</span>
                <input
                  className="num sample-qty"
                  inputMode="decimal"
                  aria-label={`${s.quantity}: ${line.product.name}`}
                  value={line.quantity}
                  onChange={(event) =>
                    setLines(
                      lines.map((row, at) =>
                        at === index ? { ...row, quantity: event.target.value } : row,
                      ),
                    )
                  }
                />
                <span className="muted">{line.product.unit}</span>
                <button
                  className="icon-button"
                  type="button"
                  aria-label={`${s.remove}: ${line.product.name}`}
                  title={s.remove}
                  onClick={() => setLines(lines.filter((_, at) => at !== index))}
                >
                  <X aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        )}
        <label className="search">
          <Search aria-hidden="true" />
          <input
            type="search"
            value={text}
            placeholder={s.findProduct}
            aria-label={s.findProduct}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        <SearchNote search={search} none={t.lookup.noProduct} left={offer.length} />
        {offer.length > 0 && (
          <div className="product-picks">
            {offer.map((row) => (
              <button
                key={row.id}
                type="button"
                className="ghost with-icon"
                onClick={() => {
                  setLines([...lines, { product: row, quantity: "1" }]);
                  setText("");
                }}
              >
                <Plus aria-hidden="true" />
                {row.name}
              </button>
            ))}
          </div>
        )}
        <SearchCut search={search} limit={PICK.few} />
        <TextField label={s.note} value={note} onChange={setNote} />
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary" type="submit" disabled={busy || lines.length === 0}>
            {s.send}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// Раздел «Образцы»: заявки по состоянию. Технолог видит все заявки, менеджер — свои.
export default function Samples({ me }: { me: Me }) {
  const [view, setView] = useStartView<View>("requested");
  const [data, setData] = useState<OfView<SamplePage> | null>(null);
  const shown = ofView(data, view);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [turn, setTurn] = useState(0);
  usePulse(() => setTurn((value) => value + 1));
  const ask = useRef(0);

  useViews(
    VIEWS.map((key) => ({
      key,
      label: s.views[key],
      count: data ? data.counts[key] : null,
      alarm: WAITING.includes(key),
    })),
    view,
    (key) => setView(key as View),
  );

  const [size, more] = useSize(view);
  const retry = () => {
    setError("");
    setTurn((value) => value + 1);
  };
  const load = useCallback(() => getJson<SamplePage>(API, { view, limit: size }), [view, size]);

  // Ответ старого запроса не перекрывает новый: номер запроса растёт.
  useEffect(() => {
    const mine = ++ask.current;
    load()
      .then((page) => {
        if (mine !== ask.current) return;
        setData({ ...page, view });
        setError("");
      })
      .catch((problem) => mine === ask.current && setError(problemText(problem)));
  }, [load, turn, view]);

  return (
    <>
      <SectionHead hint={s.hints[view]} />
      {error && <ErrorLine text={error} onRetry={retry} />}
      {!shown && !error && <p className="muted loading">{t.loading}</p>}
      {shown && shown.items.length === 0 && <Empty title={s.empty[view]} />}
      {shown && shown.items.length > 0 && (
        <div className="order-attention">
          {shown.items.map((row) => (
            <SampleCard key={row.id} row={row} onOpen={() => setOpen(row.id)} />
          ))}
        </div>
      )}
      {shown && (
        <ListMore
          {...{ size, error }}
          shown={shown.items.length}
          total={shown.total}
          onMore={more}
          onRetry={retry}
        />
      )}
      {open !== null && (
        <SampleWindow
          key={open}
          me={me}
          sampleId={open}
          openDeal={me.menu.includes("clients")}
          onClose={(changed) => {
            setOpen(null);
            if (changed) setTurn((value) => value + 1);
          }}
        />
      )}
    </>
  );
}

// Часть окна сделки: заявки на образцы этой сделки и кнопка «Заказать образцы».
export function DealSamples(props: {
  me: Me;
  dealId: number;
  turn: number;
  open: boolean;
  // Заявка и отзыв меняют этап и задачи сделки: окно сделки читает себя заново (T62, круг 73).
  onChanged: () => void;
}) {
  const [rows, setRows] = useState<SampleRequest[] | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [form, setForm] = useState(false);
  const [view, setView] = useState<number | null>(null);

  useEffect(() => {
    let active = true;
    getJson<SamplePage>(API, { deal_id: props.dealId })
      .then((page) => active && setRows(page.items))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.dealId, props.turn, again]);

  return (
    <section className="card-part">
      <h3>{s.inDeal}</h3>
      {(error || !rows) && <Reading error={error} onRetry={retry} />}
      {rows && rows.length === 0 && <p className="muted">{s.noRequests}</p>}
      {rows && rows.length > 0 && (
        <div className="order-attention">
          {rows.map((row) => (
            <SampleCard key={row.id} row={row} inDeal onOpen={() => setView(row.id)} />
          ))}
        </div>
      )}
      {props.open && props.me.actions.includes("samples.request") && (
        <div className="deal-ends">
          <button className="link with-icon" type="button" onClick={() => setForm(true)}>
            <Plus aria-hidden="true" />
            {s.ask}
          </button>
        </div>
      )}
      {form && (
        <SampleForm
          dealId={props.dealId}
          onClose={(changed) => {
            setForm(false);
            if (changed) props.onChanged();
          }}
        />
      )}
      {view !== null && (
        <SampleWindow
          key={view}
          me={props.me}
          sampleId={view}
          onClose={(changed) => {
            setView(null);
            if (changed) props.onChanged();
          }}
        />
      )}
    </section>
  );
}
