import { useCallback, useContext, useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Plus, Search } from "lucide-react";
import { ApiError, getJson, postJson, upload } from "../api";
import type { Me } from "../api";
import { DOT, formatDate, momentFact } from "../format";
import {
  afterMove,
  freshText,
  problemText,
  useAgain,
  usePulse,
  useSearch,
  useSize,
  PICK,
} from "../hooks";
import { CLAIM_STEPS, claimStart } from "../care";
import { GoView, useViews, useStartView, StartView } from "../nav";
import { t } from "../strings";
import type { Claim, ClaimPage, OrderList, Product, ProductPage } from "../types";
import { nameText } from "../dialogName";
import { onlyChanged, same, windowSaved } from "../typed";
import {
  Empty,
  ErrorLine,
  FaultLine,
  ListMore,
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
import { ClientPick } from "./Orders";
import ClientName from "./ClientName";
import OrderName from "./OrderName";

const API = "/api/v1/claims";
const c = t.claims;
const VIEWS = ["accepted", "check", "decision", "execution", "closed"] as const;
type View = (typeof VIEWS)[number];

// До решения — срок решения, после — когда решили.
const decisionMoment = (row: Claim) =>
  momentFact(c.decided, row.decided_at) ||
  (row.status === "closed" ? "" : momentFact(c.due, row.due_at));

function ClaimCard({ row, onOpen }: { row: Claim; onOpen: () => void }) {
  return (
    <button className="deal-card order-card" type="button" onClick={onOpen}>
      <span className="order-card-top">
        <b>{nameText(row.client.name)}</b>
        <span className="num">{c.title(row.id)}</span>
      </span>
      <span className="badge">{c.status[row.status]}</span>
      {row.late && <span className="badge late">{c.late}</span>}
      <small>{[row.product?.name, row.batch, row.problem].filter(Boolean).join(DOT)}</small>
      <small>{[row.owner, decisionMoment(row)].filter(Boolean).join(DOT)}</small>
    </button>
  );
}

// Поиск товара для претензии: 1 товар, выбор из каталога.
function ProductChoice(props: { value: Claim["product"]; onPick: (row: Product | null) => void }) {
  const [text, setText] = useState("");
  const search = useSearch<Product>(text, (q) =>
    getJson<ProductPage>("/api/v1/products", { q, limit: PICK.few }).then((page) => page.items),
  );

  return (
    <div className="field">
      {c.product}
      <b>{props.value?.name ?? c.noProduct}</b>
      <label className="search">
        <Search aria-hidden="true" />
        <input
          type="search"
          value={text}
          placeholder={c.findProduct}
          aria-label={c.findProduct}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      <SearchNote search={search} none={t.lookup.noProduct} />
      {search.rows.length > 0 && (
        <div className="product-picks">
          {search.rows.map((row) => (
            <button
              key={row.id}
              type="button"
              className="ghost with-icon"
              onClick={() => {
                props.onPick(row);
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
    </div>
  );
}

const submitterOf = (event: FormEvent) =>
  (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;

// Кнопка «Передать на проверку» стоит под фото, вне формы: форму называет по имени.
const FACTS = "claim-facts";

// Данные претензии: заказ клиента, товар, партия, что не так. Новая претензия и правка.
function ClaimFacts(props: {
  clientId: number;
  claim: Claim | null;
  busy: boolean;
  // hand — нажали «Передать на проверку»: правки формы пишутся до шага. null — правок нет.
  onSave: (body: Record<string, unknown> | null, hand: boolean) => void;
  // Сервер отказал: строка стоит над кнопкой формы.
  refused: ReactNode;
}) {
  const kept = props.claim?.order_id ?? null;
  const [orders, setOrders] = useState<OrderList | null>(null);
  const [lost, setLost] = useState("");
  const [again, retry] = useAgain(setLost);
  const [order, setOrder] = useState<string>(String(props.claim?.order_id ?? ""));
  const [product, setProduct] = useState<Claim["product"]>(props.claim?.product ?? null);
  const [batch, setBatch] = useState(props.claim?.batch ?? "");
  const [problem, setProblem] = useState(props.claim?.problem ?? "");

  useEffect(() => {
    let active = true;
    getJson<OrderList>("/api/v1/orders/list", { client_id: props.clientId })
      .then((page) => active && setOrders(page))
      .catch((trouble) => active && setLost(problemText(trouble)));
    return () => {
      active = false;
    };
  }, [props.clientId, again]);

  function save(event: FormEvent) {
    event.preventDefault();
    const body = {
      order_id: order ? Number(order) : null,
      product_id: product?.id ?? null,
      batch,
      problem,
    };
    const { claim } = props;
    const kept = claim && {
      order_id: claim.order_id,
      product_id: claim.product?.id ?? null,
      batch: claim.batch,
      problem: claim.problem,
    };
    const hand = submitterOf(event)?.value === "hand";
    props.onSave(hand && same(body, kept) ? null : kept ? onlyChanged(body, kept) : body, hand);
  }

  return (
    <form id={FACTS} className="form" onSubmit={save}>
      <div className="pair">
        <label className="field">
          {c.order}
          <select value={order} onChange={(event) => setOrder(event.target.value)}>
            <option value="">{c.noOrder}</option>
            {/* Заказ претензии бывает у другого менеджера: в списке его нет, а в поле он стоит. */}
            {kept !== null && !orders?.items.some((row) => row.id === kept) && (
              <option value={kept}>{`№\u00a0${kept}`}</option>
            )}
            {(orders?.items ?? []).map((row) => (
              <option key={row.id} value={row.id}>
                {c.orderOption(row.id, formatDate(row.created_at))}
              </option>
            ))}
          </select>
        </label>
        <TextField label={c.batch} value={batch} onChange={setBatch} />
      </div>
      {lost && <ErrorLine text={c.ordersLost(lost)} onRetry={retry} />}
      <ProductChoice
        value={product}
        onPick={(row) => setProduct(row && { id: row.id, name: row.name })}
      />
      <label className="field">
        {c.problem}
        <textarea rows={3} value={problem} onChange={(event) => setProblem(event.target.value)} />
      </label>
      {props.refused}
      <div className="actions">
        {/* У принятой претензии главный шаг — «Передать на проверку», сохранение второе. */}
        <button className={props.claim ? "ghost" : "primary"} type="submit" disabled={props.busy}>
          {props.claim ? c.save : c.create}
        </button>
      </div>
    </form>
  );
}

// Окно претензии: данные, фото и шаг этапа по правам сотрудника.
export function ClaimWindow(props: {
  me: Me;
  claimId: number;
  onClose: (changed: boolean) => void;
}) {
  const can = (action: string) => props.me.actions.includes(action);
  const [item, setItem] = useState<Claim | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [fault, setFault] = useState<Fault>(null);
  const [again, retry] = useAgain(setError);
  const [note, setNote] = useState<Note>(null);
  const [changed, setChanged] = useState(false);
  const [text, setText] = useState("");
  const [decision, setDecision] = useState("");
  const [source, setSource] = useState("");
  const [sending, setSending] = useState("");
  const file = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let active = true;
    getJson<Claim>(`${API}/${props.claimId}`)
      .then((data) => active && setItem(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.claimId, again]);

  async function run(at: string, work: () => Promise<Claim>, done: string) {
    setBusy(true);
    setFault(null);
    setNote(null);
    try {
      setItem(await work());
      setChanged(true);
      if (at === "") windowSaved();
      // Фото не стирает набранный итог проверки: его пишет своя кнопка (D-210).
      if (at !== "/photos") setText("");
      setNote({ ok: true, text: done });
    } catch (problem) {
      const fresh = await afterMove(problem, () => getJson<Claim>(path()));
      if (fresh) {
        setItem(fresh);
        setChanged(true);
        setNote({ ok: false, text: freshText(problem) });
      } else setFault({ at, text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  const path = (end = "") => `${API}/${props.claimId}${end}`;

  // Мешок, этикетку и партию снимают несколькими кадрами: фото выбирают разом, уходят они по
  // очереди (T62, круг 67). Одно не принято — остальные дошли, а причина названа с именем файла.
  async function addPhotos(picked: File[]) {
    const failed = new Map<string, string[]>();
    await run(
      "/photos",
      async () => {
        let fresh = item!;
        for (const [at, photo] of picked.entries()) {
          setSending(t.sendingFile(at + 1, picked.length));
          try {
            fresh = await upload<Claim>(path("/photos"), photo);
            setItem(fresh);
            setChanged(true);
          } catch (problem) {
            // Претензия ушла дальше: остальные фото тоже не примут.
            if (problem instanceof ApiError && problem.status === 409) throw problem;
            const reason = problemText(problem);
            failed.set(reason, [...(failed.get(reason) ?? []), photo.name]);
          }
        }
        return fresh;
      },
      t.saved,
    );
    setSending("");
    if (failed.size === 0) return;
    setNote(null);
    const lines = [...failed].map(([reason, names]) => t.filesFailed(names, reason));
    setFault({ at: "/photos", text: lines.join(" ") });
  }
  // Фото добавляет отдел продаж, пока претензия принята или на проверке.
  const canAddPhoto =
    item !== null &&
    (item.status === "accepted" || item.status === "check") &&
    can("claims.create");
  const step = (end: string, body: object, done: string) =>
    void run(end, () => postJson<Claim>(path(end), body), done);
  const toCheck = (facts: object | null) =>
    void run(
      "/to-check",
      async () => {
        if (facts) {
          setItem(await postJson<Claim>(path(), facts));
          setChanged(true);
          windowSaved();
        }
        return postJson<Claim>(path("/to-check"), {});
      },
      c.status.check,
    );

  return (
    <Modal title={c.title(props.claimId)} onClose={() => props.onClose(changed)} wide>
      {!item && <Reading error={error} onRetry={retry} />}
      {item && (
        <>
          <section className="card-part">
            <p className="card-line">
              <b>
                <ClientName id={item.client.id} name={item.client.name} />
              </b>
              <span className="badge">{c.status[item.status]}</span>
              {item.late && <span className="badge late">{c.late}</span>}
            </p>
            <p className="muted num">
              {[
                `${c.owner}: ${item.owner}`,
                momentFact(c.created, item.created_at),
                decisionMoment(item),
              ]
                .filter(Boolean)
                .join(DOT)}
            </p>
          </section>
          {item.status === "accepted" && can("claims.create") ? (
            <section className="card-part">
              <ClaimFacts
                clientId={item.client.id}
                claim={item}
                busy={busy}
                onSave={(body, hand) => (hand ? toCheck(body) : step("", body ?? {}, t.saved))}
                refused={<FaultLine fault={fault} at="" />}
              />
            </section>
          ) : (
            <section className="card-part">
              <dl className="fact-rows">
                <dt>{c.order}</dt>
                <dd className="num">
                  {item.order_id && item.order_open ? (
                    <OrderName id={item.order_id} text={`№\u00a0${item.order_id}`} />
                  ) : item.order_id ? (
                    `№\u00a0${item.order_id}`
                  ) : (
                    c.noOrder
                  )}
                </dd>
                <dt>{c.product}</dt>
                <dd>{item.product?.name ?? c.noProduct}</dd>
                <dt>{c.batch}</dt>
                <dd>{item.batch || "—"}</dd>
                <dt>{c.problem}</dt>
                <dd className="lines">{item.problem || "—"}</dd>
              </dl>
            </section>
          )}
          {(item.photos.length > 0 || canAddPhoto) && (
            <section className="card-part">
              <h3>{c.photos}</h3>
              {item.photos.length > 0 && (
                <div className="claim-photos">
                  {item.photos.map((photo) => (
                    <a
                      key={photo.id}
                      href={path(`/photos/${photo.id}`)}
                      target="_blank"
                      rel="noreferrer"
                    >
                      <img src={path(`/photos/${photo.id}`)} alt={photo.name} loading="lazy" />
                    </a>
                  ))}
                </div>
              )}
              {canAddPhoto && (
                <>
                  <p className="form-hint">{c.photoHint}</p>
                  <input
                    ref={file}
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    multiple
                    hidden
                    onChange={(event) => {
                      const picked = [...(event.target.files ?? [])];
                      event.target.value = "";
                      if (picked.length > 0) void addPhotos(picked);
                    }}
                  />
                  <FaultLine fault={fault} at="/photos" />
                  <div className="actions">
                    <button
                      className="ghost with-icon"
                      type="button"
                      disabled={busy}
                      onClick={() => file.current?.click()}
                    >
                      <Plus aria-hidden="true" />
                      {sending || c.addPhoto}
                    </button>
                  </div>
                </>
              )}
            </section>
          )}
          {item.status === "accepted" && can("claims.create") && (
            <>
              <FaultLine fault={fault} at="/to-check" />
              <div className="actions">
                <button className="primary" type="submit" form={FACTS} value="hand" disabled={busy}>
                  {c.toCheck}
                </button>
              </div>
            </>
          )}
          {item.check_note && (
            <section className="card-part">
              <h3>{c.check}</h3>
              <p className="lines">{item.check_note}</p>
            </section>
          )}
          {item.status === "check" && can("claims.check") && (
            <section className="card-part step">
              <form
                className="form"
                onSubmit={(event) => {
                  event.preventDefault();
                  step("/checked", { note: text }, c.status.decision);
                }}
              >
                <label className="field">
                  {c.checkHint}
                  <textarea
                    rows={3}
                    value={text}
                    onChange={(event) => setText(event.target.value)}
                  />
                </label>
                <FaultLine fault={fault} at="/checked" />
                <div className="actions">
                  <button className="primary" type="submit" disabled={busy}>
                    {c.checked}
                  </button>
                </div>
              </form>
            </section>
          )}
          {item.decision && (
            <section className="card-part">
              <h3>{c.decision}</h3>
              <p>
                <b>{c.decisions[item.decision]}</b>
                {DOT}
                {c.sources[item.source]}
              </p>
              {item.decision_note && <p className="lines">{item.decision_note}</p>}
            </section>
          )}
          {item.status === "decision" && can("claims.decide") && (
            <section className="card-part step">
              <form
                className="form"
                onSubmit={(event) => {
                  event.preventDefault();
                  step("/decide", { decision, source, note: text }, t.saved);
                }}
              >
                <div className="pair">
                  <fieldset className="checks">
                    <legend>{c.decision}</legend>
                    {Object.entries(c.decisions).map(([key, label]) => (
                      <label key={key}>
                        <input
                          type="radio"
                          name="claim-decision"
                          checked={decision === key}
                          onChange={() => setDecision(key)}
                        />
                        {label}
                      </label>
                    ))}
                  </fieldset>
                  <fieldset className="checks">
                    <legend>{c.source}</legend>
                    {Object.entries(c.sources).map(([key, label]) => (
                      <label key={key}>
                        <input
                          type="radio"
                          name="claim-source"
                          checked={source === key}
                          onChange={() => setSource(key)}
                        />
                        {label}
                      </label>
                    ))}
                  </fieldset>
                </div>
                <TextField label={c.decisionNote} value={text} onChange={setText} />
                <FaultLine fault={fault} at="/decide" />
                <div className="actions">
                  <button className="primary" type="submit" disabled={busy}>
                    {c.decide}
                  </button>
                </div>
              </form>
            </section>
          )}
          {item.execution_note && (
            <section className="card-part">
              <h3>{c.execution}</h3>
              <p className="lines">{item.execution_note}</p>
            </section>
          )}
          {item.status === "execution" && can("claims.execute") && (
            <section className="card-part step">
              <form
                className="form"
                onSubmit={(event) => {
                  event.preventDefault();
                  step("/executed", { note: text }, c.status.closed);
                }}
              >
                <TextField label={c.executionHint} value={text} onChange={setText} />
                <FaultLine fault={fault} at="/executed" />
                <div className="actions">
                  <button className="primary" type="submit" disabled={busy}>
                    {c.executed}
                  </button>
                </div>
              </form>
            </section>
          )}
          <NoteLine note={note} />
        </>
      )}
    </Modal>
  );
}

// Новая претензия: клиент, затем данные. После приёма окно претензии открывается для фото.
function NewClaim(props: { onDone: (claim: Claim | null) => void }) {
  const [clientId, setClientId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (clientId === null) {
    return (
      <ClientPick title={c.pickClient} onPick={setClientId} onClose={() => props.onDone(null)} />
    );
  }
  return (
    <Modal title={c.add} onClose={() => props.onDone(null)} wide sticky>
      <ClaimFacts
        clientId={clientId}
        claim={null}
        busy={busy}
        onSave={(body) => {
          setBusy(true);
          setError("");
          postJson<Claim>(API, { client_id: clientId, ...body })
            .then(props.onDone)
            .catch((problem) => setError(problemText(problem)))
            .finally(() => setBusy(false));
        }}
        refused={error && <ErrorLine text={error} />}
      />
    </Modal>
  );
}

// Раздел «Претензии»: этапы воронки 5. Технолог, склад и бухгалтерия видят все претензии.
export default function Claims({ me }: { me: Me }) {
  const [view, setView] = useStartView<View>("accepted");
  const goView = useContext(GoView);
  // Представление назвал адрес, плитка или выбрал человек: ответ сервера его не меняет.
  const picked = useRef(useContext(StartView) !== null);
  const [data, setData] = useState<OfView<ClaimPage> | null>(null);
  const shown = ofView(data, view);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const [turn, setTurn] = useState(0);
  usePulse(() => setTurn((value) => value + 1));
  const ask = useRef(0);

  useViews(
    VIEWS.map((key) => ({
      key,
      label: c.views[key],
      count: data ? data.counts[key] : null,
      alarm: Boolean(CLAIM_STEPS[key] && me.actions.includes(CLAIM_STEPS[key])),
    })),
    view,
    (key) => {
      picked.current = true;
      setView(key as View);
    },
  );

  const [size, more] = useSize(view);
  const load = useCallback(() => getJson<ClaimPage>(API, { view, limit: size }), [view, size]);

  // Ответ старого запроса не перекрывает новый: номер запроса растёт.
  useEffect(() => {
    const mine = ++ask.current;
    load()
      .then((page) => {
        if (mine !== ask.current) return;
        const first = picked.current ? view : (claimStart(me.actions, page.counts) as View);
        picked.current = true;
        if (first !== view) {
          setView(first);
          return;
        }
        setData({ ...page, view });
        setError("");
      })
      .catch((problem) => mine === ask.current && setError(problemText(problem)));
  }, [load, turn, view, me.actions, setView]);

  return (
    <>
      <SectionHead hint={c.hints[view]}>
        {me.actions.includes("claims.create") && (
          <button className="primary compact" type="button" onClick={() => setAdding(true)}>
            <Plus aria-hidden="true" />
            {c.add}
          </button>
        )}
      </SectionHead>
      {error && <ErrorLine text={error} onRetry={() => setTurn((value) => value + 1)} />}
      {!shown && !error && <p className="muted loading">{t.loading}</p>}
      {shown && shown.items.length === 0 && <Empty title={c.empty[view]} />}
      {shown && shown.items.length > 0 && (
        <div className="order-attention">
          {shown.items.map((row) => (
            <ClaimCard key={row.id} row={row} onOpen={() => setOpen(row.id)} />
          ))}
        </div>
      )}
      {shown && (
        <ListMore shown={shown.items.length} total={shown.total} size={size} onMore={more} />
      )}
      {adding && (
        <NewClaim
          onDone={(claim) => {
            setAdding(false);
            if (claim) {
              goView("accepted");
              setTurn((value) => value + 1);
              setOpen(claim.id);
            }
          }}
        />
      )}
      {open !== null && (
        <ClaimWindow
          key={open}
          me={me}
          claimId={open}
          onClose={(changed) => {
            setOpen(null);
            if (changed) setTurn((value) => value + 1);
          }}
        />
      )}
    </>
  );
}
