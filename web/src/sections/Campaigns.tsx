import { useCallback, useContext, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  Check,
  Copy,
  Pencil,
  Plus,
  RotateCcw,
  Send,
  Sparkles,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { askFirst } from "../ask";
import { getJson, postJson } from "../api";
import { now } from "../clock";
import {
  campaignMetric,
  fillText,
  METRICS,
  nextStep,
  sampleValues,
  segmentText,
  STATUSES,
  stopNote,
  VARIANT_METRICS,
  withCondition,
} from "../campaigns";
import { DOT, formatCount, formatStamp, momentFact } from "../format";
import {
  afterMove,
  freshText,
  problemText,
  useAgain,
  useDebounced,
  usePulse,
  useSearch,
  useSize,
  PICK,
} from "../hooks";
import { GoView, useViews, useStartView, StartView } from "../nav";
import { t } from "../strings";
import { same } from "../typed";
import type {
  AutoMessage,
  AutoMessageList,
  Campaign,
  CampaignList,
  CampaignPreview,
  CampaignResults,
  CampaignSetup,
  CampaignSuggestion,
  CampaignChain,
  ChainAction,
  ChainDraft,
  ChainList,
  ChainStep,
} from "../types";
import {
  ActionBar,
  ActionMenu,
  Empty,
  ErrorLine,
  HeadAction,
  KeptOption,
  ListMore,
  LongText,
  Modal,
  OnecLate,
  Reading,
  SearchCut,
  SearchNote,
  SectionHead,
  SectionLink,
  TextField,
  Tiles,
} from "../ui";
import type { Action } from "../ui";
import { ofView } from "../viewPage";
import type { OfView } from "../viewPage";
import { showInWindow } from "../windowFocus";

const API = "/api/v1/campaigns";
const c = t.campaigns;
// Тема письма кампании: столько же знаков держит сервер (S75).
const MAX_SUBJECT = 160;

function StatusMark({ status }: { status: string }) {
  return <span className={`badge campaign-${status}`}>{c.status[status] ?? status}</span>;
}

// Кампания «Идёт», а сообщения не уходят: экран молчал о причине (T62, круг 60).
function HeldNote({ held }: { held?: boolean }) {
  return held ? <small className="campaign-held">{c.held}</small> : null;
}

function CampaignCard({ row, onOpen }: { row: Campaign; onOpen: () => void }) {
  // Прогресс — у кампании, которая отправляет или отправляла. Ждёт РОП — только число получателей.
  // Убранный черновик получателей не имел: «0 из 0» о нём ничего не говорит.
  const started = !["draft", "approval"].includes(row.status) && row.size > 0;
  return (
    <button className="deal-card campaign-card" type="button" onClick={onOpen}>
      <span className="order-card-top">
        <b>{row.name}</b>
        <StatusMark status={row.status} />
      </span>
      <small>{[segmentText(row), row.channel].join(DOT)}</small>
      {started && (
        <>
          <span className="campaign-progress" aria-hidden="true">
            <i style={{ width: row.size ? `${(row.sent / row.size) * 100}%` : "0" }} />
          </span>
          <small className="num">{c.size(row.sent, row.size)}</small>
        </>
      )}
      {row.status === "approval" && <small className="num">{c.recipientsCount(row.size)}</small>}
      <HeldNote held={row.held} />
      {row.return_note && (
        <small className="campaign-held">
          {c.returned}: {row.return_note}
        </small>
      )}
    </button>
  );
}

// Сообщение так, как его увидит клиент: текст и строка отказа.
function MessagePreview({
  text,
  stopLine,
  label,
}: {
  text: string;
  stopLine: string;
  label: string;
}) {
  return (
    <figure className="campaign-message">
      <figcaption>{label}</figcaption>
      <div className="msg out">
        <p>{text}</p>
        {stopLine && <p className="campaign-stop">{stopLine}</p>}
      </div>
    </figure>
  );
}

type Picked = { id: number; name: string };

// Товар сегмента: поиск по названию, коду или артикулу. optional: «Любой товар» — без выбора.
function ProductPick(props: {
  value: Picked | null;
  optional: boolean;
  onChange: (value: Picked | null) => void;
}) {
  const [text, setText] = useState("");
  const search = useSearch(text, (q) => getJson<Picked[]>(`${API}/products`, { q }));

  if (props.value) {
    return (
      <div className="field">
        {c.product}
        <span className="campaign-product">
          <b>{props.value.name}</b>
          <button className="link" type="button" onClick={() => props.onChange(null)}>
            {c.productChange}
          </button>
        </span>
      </div>
    );
  }
  return (
    <div className="field">
      <label className="field">
        {props.optional ? `${c.product}\u00a0· ${c.productAny}` : c.product}
        <input
          type="search"
          value={text}
          placeholder={c.productSearch}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      <SearchNote search={search} none={t.lookup.noProduct} />
      {search.rows.length > 0 && (
        <ul className="campaign-picks">
          {search.rows.map((row) => (
            <li key={row.id}>
              <button
                className="link"
                type="button"
                onClick={() => props.onChange({ id: row.id, name: row.name })}
              >
                {row.name}
              </button>
            </li>
          ))}
        </ul>
      )}
      <SearchCut search={search} limit={PICK.products} />
    </div>
  );
}

// Группа товара сегмента. Группу черновика переименовали в 1С — список её называет: раньше он
// показывал первую из каталога, а «Сохранить» отказывал (T62, круг 61).
function GroupSelect(props: {
  label: string;
  value: string;
  groups: string[];
  onChange: (value: string) => void;
}) {
  return (
    <label className="field">
      {props.label}
      <select value={props.value} onChange={(event) => props.onChange(event.target.value)}>
        {!props.groups.includes(props.value) && (
          <option value={props.value} disabled>
            {props.value ? t.keptOption(props.value) : t.notChosen}
          </option>
        )}
        {props.groups.map((name) => (
          <option key={name} value={name}>
            {name}
          </option>
        ))}
      </select>
    </label>
  );
}

// Новая кампания и правка черновика. Получатели считаются при каждой смене сегмента и номера.
function CampaignEditor(props: {
  setup: CampaignSetup;
  campaign: Campaign | null;
  // Сегмент от ИИ (S77): новая кампания начинается с его фильтра и названия.
  idea?: CampaignSuggestion | null;
  // Повтор прошлой кампании: новый черновик с её сегментом и текстом (T62, круг 74).
  copy?: Campaign | null;
  onClose: (saved: Campaign | null) => void;
}) {
  const saved = props.campaign;
  const from = saved ?? props.copy ?? null;
  const start =
    saved ??
    (props.copy ? { ...props.copy, name: c.repeatName(props.copy.name) } : null) ??
    (props.idea ? { ...props.idea.target, name: props.idea.title } : null);
  const [name, setName] = useState(start?.name ?? "");
  const [segment, setSegment] = useState(start?.segment ?? "all");
  const [city, setCity] = useState(start?.city ?? "");
  const [channel, setChannel] = useState<number>(
    from?.channel_id ?? props.setup.channels[0]?.id ?? 0,
  );
  const [text, setText] = useState(from?.text ?? "");
  const [textB, setTextB] = useState(from?.text_b ?? "");
  // Кампания с почтового ящика уходит письмом: у письма есть тема (S75).
  const [subject, setSubject] = useState(from?.subject ?? "");
  const mailbox = props.setup.channels.find((row) => row.id === channel)?.kind === "email";
  const [product, setProduct] = useState<Picked | null>(
    from?.product_id ? { id: from.product_id, name: from.product } : null,
  );
  const groups = props.setup.groups;
  const [group, setGroup] = useState(start?.group || groups[0] || "");
  const [groupWithout, setGroupWithout] = useState(start?.group_without || groups[1] || "");
  const [preview, setPreview] = useState<CampaignPreview | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [again, retry] = useAgain(setPreviewError);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const place = useDebounced(city.trim());
  const ask = useRef(0);

  const productId = product?.id ?? null;
  // Сегмент без нужного выбора ещё не считается: город, товар или 2 разные группы.
  const waiting =
    (segment === "city" && !place) ||
    (segment === "product" && productId === null) ||
    (segment === "white_spot" && (!group || !groupWithout || group === groupWithout)) ||
    (segment === "stopped" && !group);

  useEffect(() => {
    if (!channel || waiting) return;
    const mine = ++ask.current;
    const target = {
      segment,
      city: place,
      product_id: productId,
      group,
      group_without: groupWithout,
    };
    postJson<CampaignPreview>(`${API}/preview`, { ...target, channel_id: channel })
      .then((answer) => {
        if (mine !== ask.current) return;
        setPreview(answer);
        setPreviewError("");
      })
      .catch((problem) => mine === ask.current && setPreviewError(problemText(problem)));
  }, [segment, place, channel, productId, group, groupWithout, waiting, again]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const body = {
      name,
      segment,
      city,
      product_id: productId,
      group,
      group_without: groupWithout,
      channel_id: channel,
      text,
      text_b: textB,
      subject: mailbox ? subject : "",
    };
    try {
      const path = saved ? `${API}/${saved.id}` : API;
      const made = await postJson<Campaign>(path, body, saved?.updated_at);
      props.onClose(made);
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  const shown = waiting ? null : preview;
  return (
    <Modal title={saved ? c.editTitle : c.newTitle} wide sticky onClose={() => props.onClose(null)}>
      <form className="form campaign-form" onSubmit={save}>
        <TextField label={c.name} required value={name} onChange={setName} />
        <div className="pair">
          <label className="field">
            {c.segment}
            <select value={segment} onChange={(event) => setSegment(event.target.value)}>
              {props.setup.segments.map((key) => (
                <option key={key} value={key}>
                  {c.segments[key] ?? key}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            {c.channel}
            <select value={channel} onChange={(event) => setChannel(Number(event.target.value))}>
              <KeptOption value={channel} among={props.setup.channels} name={from?.channel} />
              {props.setup.channels.map((row) => (
                <option key={row.id} value={row.id}>
                  {c.channelLoad(row.title, row.sent_today, row.limit)}
                </option>
              ))}
            </select>
          </label>
        </div>
        {segment === "city" && (
          <TextField label={c.city} required value={city} onChange={setCity} />
        )}
        {c.segmentHints[segment] && <p className="form-hint">{c.segmentHints[segment]}</p>}
        {(segment === "product" || segment === "waitlist") && (
          <ProductPick value={product} optional={segment === "waitlist"} onChange={setProduct} />
        )}
        {segment === "white_spot" && (
          <div className="pair">
            <GroupSelect label={c.groupHave} value={group} groups={groups} onChange={setGroup} />
            <GroupSelect
              label={c.groupWithout}
              value={groupWithout}
              groups={groups}
              onChange={setGroupWithout}
            />
          </div>
        )}
        {segment === "stopped" && (
          <GroupSelect label={c.groupStopped} value={group} groups={groups} onChange={setGroup} />
        )}
        {segment === "white_spot" && group && group === groupWithout && (
          <p className="error">{t.errors.same_group}</p>
        )}
        <section className="campaign-audience" aria-live="polite">
          <h3>{c.audience}</h3>
          {previewError && <ErrorLine text={previewError} onRetry={retry} />}
          {!shown && !previewError && !waiting && <p className="muted">{c.checking}</p>}
          {shown && (
            <>
              <dl className="campaign-funnel">
                <div>
                  <dt>{c.inSegment}</dt>
                  <dd className="num">{formatCount(shown.segment)}</dd>
                </div>
                <div>
                  <dt>{c.noConsent}</dt>
                  <dd className="num">{formatCount(shown.no_consent)}</dd>
                </div>
                <div>
                  <dt>{c.noDialog}</dt>
                  <dd className="num">{formatCount(shown.no_dialog)}</dd>
                </div>
                <div>
                  <dt>{c.control}</dt>
                  <dd className="num">{formatCount(shown.control)}</dd>
                </div>
                <div className="campaign-total">
                  <dt>{c.recipients}</dt>
                  <dd className="num">{formatCount(shown.recipients)}</dd>
                </div>
              </dl>
              {shown.control > 0 && <p className="muted">{c.controlHint}</p>}
              {shown.approval && <p className="muted">{c.approvalNote}</p>}
              {(shown.no_consent > 0 || shown.segment === 0) && (
                <p className="muted">{c.consentHint}</p>
              )}
            </>
          )}
          <p className="muted">{c.rules}</p>
        </section>
        {mailbox && (
          <label className="field">
            {c.subject}
            <LongText
              line
              required
              limit={MAX_SUBJECT}
              value={subject}
              onChange={(event) => setSubject(event.target.value)}
            />
            <span className="form-hint">{c.subjectHint}</span>
          </label>
        )}
        <label className="field">
          {c.text}
          <LongText
            rows={4}
            required
            limit={1000}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
          <span className="form-hint">{c.textHint}</span>
        </label>
        <label className="field">
          {c.textB}
          <LongText
            rows={3}
            limit={1000}
            value={textB}
            onChange={(event) => setTextB(event.target.value)}
          />
          <span className="form-hint">{c.textBHint}</span>
        </label>
        {textB.trim() && shown && !shown.ab && <p className="error">{c.abSmall}</p>}
        <p className="muted">{stopNote(text, textB)}</p>
        {text.trim() && (
          <MessagePreview
            text={text.trim()}
            stopLine={props.setup.stop_line}
            label={textB.trim() ? c.variant("a") : c.message}
          />
        )}
        {textB.trim() && (
          <MessagePreview
            text={textB.trim()}
            stopLine={props.setup.stop_line}
            label={c.variant("b")}
          />
        )}
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy}>
            {busy ? t.saving : c.save}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function Results({ results, going }: { results: CampaignResults; going: boolean }) {
  // Все сообщения не ушли: «результат появится» было бы неправдой (T62).
  if (results.sent === 0 && !results.lost)
    return <p className="muted">{going ? c.noResults : c.nothingSent}</p>;
  const shown = METRICS.filter(([key]) => {
    if (key === "control_conversion" || key === "effect") return results.control > 0;
    if (key === "skipped") return results.skipped > 0;
    if (key === "lost") return (results.lost ?? 0) > 0;
    return true;
  });
  return (
    <>
      <p className="muted">{c.resultsHint}</p>
      <Tiles>
        {shown.map(([key, kind]) => (
          <div className="stat-tile" key={key}>
            <span>{c.metrics[key]}</span>
            <b className="num">{campaignMetric(kind, results[key as keyof CampaignResults])}</b>
          </div>
        ))}
      </Tiles>
      {results.variants.length > 0 && <h3 className="campaign-variants">{c.variants}</h3>}
      {results.variants.length > 0 && (
        <div className="report-table-wrap">
          <table className="report-table cards">
            <thead>
              <tr>
                <th>{c.message}</th>
                {VARIANT_METRICS.map(([key]) => (
                  <th key={key} className="num">
                    {c.metrics[key]}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {results.variants.map((row) => (
                <tr key={row.variant}>
                  <td>{c.variant(row.variant)}</td>
                  {VARIANT_METRICS.map(([key, kind]) => (
                    <td key={key} className="num" data-title={c.metrics[key]}>
                      {campaignMetric(kind, row[key as keyof typeof row])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

// Действия кампании стоят внизу окна, как у заказа: главное первым (T62).
function CampaignActions(props: {
  row: Campaign;
  busy: boolean;
  fault: string;
  onAct: (action: "approve") => void;
  onAsk: (action: "launch" | "stop" | "return") => void;
  onEdit: (campaign: Campaign) => void;
  // Повторить может тот, кто готовит кампании.
  onCopy?: (campaign: Campaign) => void;
}) {
  const { row } = props;
  const can = (action: string) => row.actions.includes(action);
  // «Утвердить» запускает рассылку так же, как «Запустить»: оба шага называют число получателей.
  const approve = async () => {
    if (await askFirst(c.approveAsk(row.size))) props.onAct("approve");
  };
  const main: Action | undefined = can("launch")
    ? { label: c.launch, icon: Send, onPick: () => props.onAsk("launch") }
    : can("approve")
      ? { label: c.approve, icon: Check, onPick: approve }
      : undefined;
  const items: Action[] = [];
  if (can("edit")) items.push({ label: c.edit, icon: Pencil, onPick: () => props.onEdit(row) });
  if (can("return"))
    items.push({ label: c.giveBack, icon: RotateCcw, onPick: () => props.onAsk("return") });
  if (props.onCopy && ["done", "stopped"].includes(row.status))
    items.push({ label: c.repeat, icon: Copy, onPick: () => props.onCopy?.(row) });
  if (can("stop") && row.status === "draft")
    items.push({ label: c.drop, icon: Trash2, onPick: () => props.onAsk("stop") });
  else if (can("stop"))
    items.push({ label: c.stop, icon: Square, danger: true, onPick: () => props.onAsk("stop") });
  return <ActionBar main={main} items={items} busy={props.busy} fault={props.fault} />;
}

// Причина возврата: без неё автор не знал бы, что исправить.
function ReturnWindow(props: {
  busy: boolean;
  fault: string;
  onReturn: (note: string) => void;
  onClose: () => void;
}) {
  const [note, setNote] = useState("");
  function send(event: FormEvent) {
    event.preventDefault();
    props.onReturn(note);
  }
  return (
    <Modal title={c.giveBackTitle} onClose={props.onClose}>
      <form className="form" onSubmit={send}>
        <p className="form-hint">{c.giveBackHint}</p>
        <label className="field">
          {c.giveBackNote}
          <LongText
            rows={3}
            required
            limit={500}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        </label>
        {props.fault && <ErrorLine text={props.fault} />}
        <div className="actions">
          <button
            className="primary compact with-icon"
            type="submit"
            disabled={props.busy || !note.trim()}
          >
            <RotateCcw aria-hidden="true" />
            {c.giveBack}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// Окно кампании: свойства слева, сообщение и результат справа, действия внизу.
function CampaignWindow(props: {
  campaignId: number;
  setup: CampaignSetup;
  onEdit: (campaign: Campaign) => void;
  onCopy: (campaign: Campaign) => void;
  // Этап сменился: список под окном показывает этап, где кампания теперь.
  onMoved: (status: string) => void;
  onClose: () => void;
}) {
  const [giving, setGiving] = useState(false);
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    getJson<Campaign>(`${API}/${props.campaignId}`)
      .then((answer) => active && setCampaign(answer))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.campaignId, again]);

  async function act(action: "launch" | "approve" | "stop" | "return", note = "") {
    setBusy(true);
    setError("");
    try {
      // Запускают и утверждают тот текст, который видят: его мог изменить другой человек (D-236).
      // «Остановить» от текста не зависит и ждать не должно.
      const seen = action === "stop" ? undefined : campaign?.updated_at;
      const body = action === "return" ? { note } : {};
      const moved = await postJson<Campaign>(`${API}/${props.campaignId}/${action}`, body, seen);
      setCampaign(moved);
      setGiving(false);
      // Черновик убрали: человек остаётся в черновиках, окно закрыто.
      if (action === "stop" && campaign?.status === "draft") props.onClose();
      else props.onMoved(moved.status);
    } catch (problem) {
      const read = () => getJson<Campaign>(`${API}/${props.campaignId}`);
      const fresh = await afterMove(problem, read);
      if (fresh) setCampaign(fresh);
      setError(fresh ? freshText(problem) : problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  // Перед запуском человек видит, сколько клиентов получат сообщение.
  async function askLaunch(row: Campaign) {
    let size: number;
    setBusy(true);
    setError("");
    try {
      const shown = await postJson<CampaignPreview>(`${API}/preview`, {
        segment: row.segment,
        city: row.city,
        channel_id: row.channel_id,
      });
      size = shown.recipients;
    } catch (problem) {
      setError(problemText(problem));
      return;
    } finally {
      setBusy(false);
    }
    // Некому отправлять — нет и вопроса: ответ «да» всё равно закончился бы отказом.
    if (!size) setError(t.errors.no_recipients);
    else if (await askFirst(c.launchAsk(size))) void act("launch");
  }

  async function askStop(row: Campaign) {
    if (await askFirst(row.status === "draft" ? c.dropAsk : c.stopAsk)) void act("stop");
  }

  const row = campaign;
  const labels = c.props;
  const ask = (what: "launch" | "stop" | "return") => {
    setError("");
    if (what === "return") setGiving(true);
    else if (row) void (what === "launch" ? askLaunch(row) : askStop(row));
  };
  return (
    <Modal title={row?.name ?? c.card} xl onClose={props.onClose}>
      {!row && <Reading error={error} onRetry={retry} />}
      {row && (
        <div className="order-layout">
          <aside className="order-props" aria-label={c.propsTitle}>
            <dl className="props">
              <div>
                <dt>{labels.status}</dt>
                <dd>
                  <StatusMark status={row.status} />
                </dd>
              </div>
              <div>
                <dt>{labels.segment}</dt>
                <dd>{segmentText(row)}</dd>
              </div>
              <div>
                <dt>{labels.channel}</dt>
                <dd>{row.channel}</dd>
              </div>
              {row.subject && (
                <div>
                  <dt>{c.subject}</dt>
                  <dd>{row.subject}</dd>
                </div>
              )}
              {row.size > 0 && (
                <div>
                  <dt>{labels.size}</dt>
                  <dd className="num">
                    {row.status === "approval" ? formatCount(row.size) : c.size(row.sent, row.size)}
                  </dd>
                </div>
              )}
              {row.control_size > 0 && (
                <div>
                  <dt>{labels.control}</dt>
                  <dd className="num">{formatCount(row.control_size)}</dd>
                </div>
              )}
              <div>
                <dt>{labels.created}</dt>
                <dd>
                  {[
                    row.created_by || (row.origin ? c.createdBySystem : ""),
                    formatStamp(row.created_at),
                  ]
                    .filter(Boolean)
                    .join(", ")}
                </dd>
              </div>
              {row.approved_by && (
                <div>
                  <dt>{labels.approved}</dt>
                  <dd>{row.approved_by}</dd>
                </div>
              )}
              {row.started_at && (
                <div>
                  <dt>{labels.started}</dt>
                  <dd>{formatStamp(row.started_at)}</dd>
                </div>
              )}
              {row.finished_at && (
                <div>
                  <dt>{labels.finished}</dt>
                  <dd>{formatStamp(row.finished_at)}</dd>
                </div>
              )}
            </dl>
          </aside>
          <div className="order-work">
            {row.status === "approval" && <p className="muted">{c.hints.approval}</p>}
            {row.held && <p className="notice-warn">{c.heldHint(row.channel)}</p>}
            {row.return_note && (
              <p className="order-note lines" role="note">
                <b>{c.returned}:</b> {row.return_note}
              </p>
            )}
            <MessagePreview
              text={row.text}
              stopLine={props.setup.stop_line}
              label={row.text_b ? c.variant("a") : c.message}
            />
            {row.text_b && (
              <MessagePreview
                text={row.text_b}
                stopLine={props.setup.stop_line}
                label={c.variant("b")}
              />
            )}
            {/* До решения РОП отправлять нечего: пустой «Результат» только мешал решать. */}
            {row.results && !["draft", "approval"].includes(row.status) && (
              <section className="report-part campaign-results">
                <h2>{c.results}</h2>
                <Results results={row.results} going={row.status === "running"} />
              </section>
            )}
          </div>
        </div>
      )}
      {row && (
        <CampaignActions
          row={row}
          busy={busy}
          fault={giving ? "" : error}
          onAct={act}
          onAsk={ask}
          onEdit={props.onEdit}
          onCopy={props.setup.can_work ? props.onCopy : undefined}
        />
      )}
      {giving && (
        <ReturnWindow
          busy={busy}
          fault={error}
          onReturn={(note) => void act("return", note)}
          onClose={() => setGiving(false)}
        />
      )}
    </Modal>
  );
}

function AutoEditor(props: {
  row: AutoMessage;
  setup: CampaignSetup;
  onClose: (list: AutoMessageList | null) => void;
}) {
  const { row } = props;
  const [enabled, setEnabled] = useState(row.enabled);
  const [text, setText] = useState(row.text);
  const [channel, setChannel] = useState<number | null>(row.channel_id);
  // Пример данных заказа считается 1 раз при открытии окна. Поле не этого сообщения
  // остаётся в примере как есть: «{срок}» у «Заказ собран».
  const [sample] = useState(() => {
    const values = sampleValues(now(), {
      product: c.autoSampleProduct,
      products: c.autoSampleNew,
      prices: c.autoSamplePrice,
    });
    return Object.fromEntries(row.fields.map((name) => [name, values[name] ?? ""]));
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const body = { enabled, text, channel_id: channel };
      const path = `${API}/auto/${row.kind}`;
      props.onClose(await postJson<AutoMessageList>(path, body, row.updated_at));
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal
      title={c.autoKinds[row.kind] ?? row.kind}
      wide
      sticky
      onClose={() => props.onClose(null)}
    >
      <form className="form campaign-form" onSubmit={save}>
        <p className="muted">{c.autoWhen[row.kind]}</p>
        <span className="switch" role="group" aria-label={c.autoKinds[row.kind]}>
          <button type="button" aria-pressed={enabled} onClick={() => setEnabled(true)}>
            {c.autoOn}
          </button>
          <button type="button" aria-pressed={!enabled} onClick={() => setEnabled(false)}>
            {c.autoOff}
          </button>
        </span>
        {enabled && !row.enabled && <p className="form-hint">{c.autoOnHint}</p>}
        <label className="field">
          {c.channel}
          <select
            value={channel ?? ""}
            onChange={(event) => setChannel(event.target.value ? Number(event.target.value) : null)}
          >
            <option value="">{c.autoChannelAny}</option>
            <KeptOption value={channel} among={props.setup.channels} name={row.channel} />
            {props.setup.channels.map((item) => (
              <option key={item.id} value={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          {c.text}
          <LongText
            rows={4}
            required
            limit={1000}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
          <span className="form-hint">
            {(row.drafts !== null
              ? c.autoFieldsEvent
              : row.kind === "back_in_stock"
                ? c.autoFieldsWaiting
                : c.autoFields)(row.fields.map((name) => `{${name}}`).join(", "))}
          </span>
        </label>
        {text.trim() && (
          <MessagePreview
            text={fillText(text.trim(), sample)}
            stopLine=""
            label={
              row.drafts !== null
                ? c.autoSampleEvent
                : row.kind === "back_in_stock"
                  ? c.autoSampleWaiting
                  : c.autoSample
            }
          />
        )}
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy}>
            {busy ? t.saving : t.save}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// Представление «Автосообщения»: 7 событий заказа, каждое включает маркетолог или РОП.
function AutoMessages({ setup }: { setup: CampaignSetup }) {
  const [data, setData] = useState<AutoMessageList | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<AutoMessage | null>(null);
  const [turn, setTurn] = useState(0);

  useEffect(() => {
    let active = true;
    getJson<AutoMessageList>(`${API}/auto`)
      .then((answer) => {
        if (!active) return;
        setData(answer);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn]);

  return (
    <>
      {error && <ErrorLine text={error} onRetry={() => setTurn((value) => value + 1)} />}
      {!data && !error && <p className="muted loading">{t.loading}</p>}
      <OnecLate what="auto" />
      {data && (
        <div className="order-attention">
          {data.items.map((row) => (
            <button
              key={row.kind}
              className="deal-card campaign-card"
              type="button"
              disabled={!data.can_work}
              onClick={() => setOpen(row)}
            >
              <span className="order-card-top">
                <b>{c.autoKinds[row.kind] ?? row.kind}</b>
                <span className={row.enabled ? "badge campaign-running" : "badge"}>
                  {row.enabled ? c.autoOn : c.autoOff}
                </span>
              </span>
              <small>{c.autoWhen[row.kind]}</small>
              <span className="campaign-auto-text">{row.text}</span>
              <small className="num">
                {[
                  row.drafts === null
                    ? c.autoStats(row.sent, row.skipped, data.days, row.lost)
                    : c.autoDrafts(row.drafts, data.days),
                  momentFact(c.autoLast, row.last_sent_at),
                  row.ads ? c.autoAds : "",
                  row.channel,
                ]
                  .filter(Boolean)
                  .join(DOT)}
              </small>
              <HeldNote held={row.held} />
            </button>
          ))}
        </div>
      )}
      {open && (
        <AutoEditor
          row={open}
          setup={setup}
          onClose={(list) => {
            setOpen(null);
            if (list) setData(list);
            else setTurn((value) => value + 1);
          }}
        />
      )}
    </>
  );
}

// Действие шага цепочки или ветки «иначе»: что сделать, кому и текст.
function ChainActionFields(props: {
  action: ChainAction;
  onChange: (action: ChainAction) => void;
}) {
  const { action } = props;
  return (
    <>
      <label className="field">
        {c.chainDo}
        <select
          value={action.do}
          onChange={(event) => props.onChange({ ...action, do: event.target.value })}
        >
          {Object.entries(c.chainActions).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      {action.do === "task" && (
        <label className="field">
          {c.chainWho}
          <select
            value={action.to ?? "owner"}
            onChange={(event) => props.onChange({ ...action, to: event.target.value })}
          >
            {Object.entries(c.chainTo).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
      )}
      <label className="field chain-text">
        {c.chainText}
        <LongText
          rows={2}
          required
          limit={action.do === "task" ? 200 : 1000}
          value={action.text}
          onChange={(event) => props.onChange({ ...action, text: event.target.value })}
        />
        {action.do === "message" && <span className="form-hint">{c.chainFieldsHint}</span>}
      </label>
    </>
  );
}

function ChainEditor(props: {
  chain: CampaignChain | ChainDraft;
  setup: CampaignSetup;
  onClose: (list: ChainList | null) => void;
}) {
  const saved = "id" in props.chain ? props.chain : null;
  const [name, setName] = useState(props.chain.name);
  const [trigger, setTrigger] = useState(props.chain.trigger);
  const [channel, setChannel] = useState<number | null>(props.chain.channel_id ?? null);
  const [enabled, setEnabled] = useState(Boolean(props.chain.enabled));
  const [steps, setSteps] = useState<ChainStep[]>(props.chain.steps);
  const list = useRef<HTMLOListElement>(null);
  const [added, setAdded] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Новый шаг встаёт ниже видимой части окна: окно само прокручивается к нему.
  useEffect(() => {
    if (added) showInWindow(list.current?.lastElementChild as HTMLElement | null);
  }, [added]);

  function change(index: number, step: ChainStep) {
    setSteps((rows) => rows.map((row, at) => (at === index ? step : row)));
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const body = { name, trigger, channel_id: channel, steps, enabled };
      const url = saved ? `${API}/chains/${saved.id}` : `${API}/chains`;
      props.onClose(await postJson<ChainList>(url, body, saved?.updated_at));
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal
      title={name || c.chainNew}
      wide
      sticky
      onClose={() => props.onClose(null)}
      unsaved={!same(steps, props.chain.steps)}
    >
      <form className="form campaign-form" onSubmit={save}>
        <label className="field">
          {c.chainName}
          <input
            required
            maxLength={120}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </label>
        <label className="field">
          {c.chainTrigger}
          <select value={trigger} onChange={(event) => setTrigger(event.target.value)}>
            {Object.entries(c.chainTriggers).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          {c.channel}
          <select
            value={channel ?? ""}
            onChange={(event) => setChannel(event.target.value ? Number(event.target.value) : null)}
          >
            <option value="">{c.autoChannelAny}</option>
            <KeptOption
              value={channel}
              among={props.setup.channels}
              name={"channel" in props.chain ? props.chain.channel : null}
            />
            {props.setup.channels.map((item) => (
              <option key={item.id} value={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <span className="switch" role="group" aria-label={c.chainsView}>
          <button type="button" aria-pressed={enabled} onClick={() => setEnabled(true)}>
            {c.autoOn}
          </button>
          <button type="button" aria-pressed={!enabled} onClick={() => setEnabled(false)}>
            {c.autoOff}
          </button>
        </span>
        {enabled && !saved?.enabled && <p className="form-hint">{c.chainOnHint}</p>}
        <ol className="chain-steps" ref={list}>
          {steps.map((step, index) => (
            <li key={index} className="chain-step">
              <div className="chain-step-head">
                <b>{c.chainStep(index + 1)}</b>
                <button
                  className="icon-button"
                  type="button"
                  aria-label={c.chainRemoveStep}
                  title={c.chainRemoveStep}
                  disabled={steps.length === 1}
                  onClick={() => setSteps((rows) => rows.filter((_, at) => at !== index))}
                >
                  <X aria-hidden="true" />
                </button>
              </div>
              <div className="chain-step-grid">
                <label className="field">
                  {c.chainDay}
                  <input
                    className="num"
                    type="number"
                    min={0}
                    max={90}
                    required
                    value={step.day}
                    onChange={(event) =>
                      change(index, { ...step, day: Number(event.target.value) })
                    }
                  />
                </label>
                <label className="field">
                  {c.chainIf}
                  <select
                    value={step.if}
                    onChange={(event) => change(index, withCondition(step, event.target.value))}
                  >
                    {Object.entries(c.chainIfs).map(([key, label]) => (
                      <option key={key} value={key}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <ChainActionFields
                action={step}
                onChange={(action) => change(index, { ...step, ...action })}
              />
              {step.if !== "always" && (
                <label className="check">
                  <input
                    type="checkbox"
                    checked={Boolean(step.else)}
                    onChange={(event) =>
                      change(
                        index,
                        event.target.checked
                          ? { ...step, else: { do: "task", to: "owner", text: "" } }
                          : withCondition(withCondition(step, "always"), step.if),
                      )
                    }
                  />
                  {c.chainElse}
                </label>
              )}
              {step.else && (
                <div className="chain-else">
                  <ChainActionFields
                    action={step.else}
                    onChange={(action) => change(index, { ...step, else: action })}
                  />
                </div>
              )}
            </li>
          ))}
        </ol>
        <button
          className="ghost compact with-icon"
          type="button"
          disabled={steps.length >= 10}
          onClick={() => {
            setSteps((rows) => [...rows, nextStep(rows)]);
            setAdded((count) => count + 1);
          }}
        >
          <Plus aria-hidden="true" />
          {c.chainAddStep}
        </button>
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary compact" type="submit" disabled={busy}>
            {busy ? t.saving : t.save}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// Представление «Цепочки» (S103): список цепочек и редактор шагов.
function Chains({ setup }: { setup: CampaignSetup }) {
  const [data, setData] = useState<ChainList | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<CampaignChain | ChainDraft | null>(null);
  const [turn, setTurn] = useState(0);

  useEffect(() => {
    let active = true;
    getJson<ChainList>(`${API}/chains`)
      .then((answer) => {
        if (!active) return;
        setData(answer);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn]);

  return (
    <>
      {data?.can_work && (
        <HeadAction>
          <ActionMenu
            items={[
              {
                label: c.chainSample,
                icon: Copy,
                onPick: () => setOpen({ ...data.sample, enabled: false }),
              },
            ]}
          />
          <button
            className="primary compact with-icon"
            type="button"
            onClick={() => setOpen({ name: "", trigger: "return", steps: [nextStep([])] })}
          >
            <Plus aria-hidden="true" />
            {c.chainNew}
          </button>
        </HeadAction>
      )}
      {error && <ErrorLine text={error} onRetry={() => setTurn((value) => value + 1)} />}
      {!data && !error && <p className="muted loading">{t.loading}</p>}
      {data && data.items.length === 0 && <Empty title={c.chainEmpty} />}
      {data && data.items.length > 0 && (
        <div className="order-attention">
          {data.items.map((row) => (
            <button
              key={row.id}
              className="deal-card campaign-card"
              type="button"
              disabled={!data.can_work}
              onClick={() => setOpen(row)}
            >
              <span className="order-card-top">
                <b>{row.name}</b>
                <span className={row.enabled ? "badge campaign-running" : "badge"}>
                  {row.enabled ? c.autoOn : c.autoOff}
                </span>
              </span>
              <small>{c.chainTriggers[row.trigger] ?? row.trigger}</small>
              <small>
                {[c.chainSteps(row.steps.length), row.channel].filter(Boolean).join(DOT)}
              </small>
              <small className="num">{c.chainRuns(row.runs)}</small>
              <HeldNote held={row.held} />
            </button>
          ))}
        </div>
      )}
      {open && (
        <ChainEditor
          chain={open}
          setup={setup}
          onClose={(list) => {
            setOpen(null);
            if (list) setData(list);
            else setTurn((value) => value + 1);
          }}
        />
      )}
    </>
  );
}

// Раздел «Кампании»: этапы кампаний — представления, окно кампании, редактор черновика.
export default function Campaigns() {
  const [setup, setSetup] = useState<CampaignSetup | null>(null);
  const [setupError, setSetupError] = useState("");
  const [view, setView] = useStartView<string>("draft");
  const goView = useContext(GoView);
  const [data, setData] = useState<OfView<CampaignList> | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [editing, setEditing] = useState<Campaign | "new" | null>(null);
  // Сегменты от ИИ (S77): окно предложений и выбранный сегмент для новой кампании.
  const [ideas, setIdeas] = useState(false);
  const [idea, setIdea] = useState<CampaignSuggestion | null>(null);
  const [copy, setCopy] = useState<Campaign | null>(null);
  const [turn, setTurn] = useState(0);
  usePulse(() => setTurn((value) => value + 1));
  const ask = useRef(0);
  // Представление назвал адрес или выбрал человек: ответ сервера его не меняет.
  const [picked, setPicked] = useState(useContext(StartView) !== null);
  const shown = picked ? ofView(data, view) : null;

  // Настройку читаем, пока она не придёт: без неё нет кнопок, «Цепочек» и «Автосообщений». Раньше
  // её читали 1 раз, и после сбоя связи раздел стоял без них до обновления вкладки (T62, круг 123).
  useEffect(() => {
    if (setup) return;
    let active = true;
    getJson<CampaignSetup>(`${API}/setup`)
      .then((answer) => {
        if (!active) return;
        setSetup(answer);
        setSetupError("");
      })
      .catch((problem) => {
        if (!active) return;
        setSetupError(problemText(problem));
        setPicked(true);
      });
    return () => {
      active = false;
    };
  }, [setup, turn]);

  // РОП начинает с того, что ждёт его решения. Не ждёт ничего — с черновиков (T62). До выбора
  // раздел пишет «Загрузка…»: показанные черновики не сменяются другим списком под рукой.
  if (!picked && setup && data) {
    setPicked(true);
    if (setup.can_approve && (data.counts.approval ?? 0) > 0) setView("approval");
  }

  useViews(
    [
      ...STATUSES.map((key) => ({
        key,
        label: c.views[key],
        count: data ? (data.counts[key] ?? 0) : null,
        alarm: key === "approval" && Boolean(setup?.can_approve),
      })),
      { key: "chains", label: c.chainsView },
      { key: "auto", label: c.autoView },
    ],
    view,
    (key) => {
      setPicked(true);
      setView(key);
    },
  );
  const chains = view === "chains";
  // «Цепочки» и «Автосообщения» — не этапы кампаний: свой список и свои кнопки.
  const auto = view === "auto" || chains;

  const [size, more] = useSize(view);
  const retry = () => {
    setError("");
    setSetupError("");
    setTurn((value) => value + 1);
  };
  const load = useCallback(
    () => getJson<CampaignList>(API, { status: view, limit: size }),
    [view, size],
  );

  // Ответ старого запроса не перекрывает новый.
  useEffect(() => {
    if (view === "auto" || view === "chains") return;
    const mine = ++ask.current;
    load()
      .then((page) => {
        if (mine !== ask.current) return;
        setData({ ...page, view });
        setError("");
      })
      .catch((problem) => mine === ask.current && setError(problemText(problem)));
  }, [load, turn, view]);

  const noChannels = setup !== null && setup.channels.length === 0;
  const blocked = noChannels && setup.can_work;
  const idle = !auto && shown !== null && shown.items.length === 0;
  // 2 чтения, «Повторить» 1 на оба: строка об ошибке тоже 1.
  const failed = setupError || (auto ? "" : error);
  return (
    <>
      <SectionHead hint={chains ? c.chainsHint : auto ? c.autoHint : c.hints[view]}>
        {setup?.can_work && !noChannels && !auto && (
          <>
            <button
              className="ghost compact with-icon"
              type="button"
              onClick={() => setIdeas(true)}
            >
              <Sparkles aria-hidden="true" />
              {c.suggestButton}
            </button>
            <button
              className="primary compact with-icon"
              type="button"
              onClick={() => {
                setIdea(null);
                setCopy(null);
                setEditing("new");
              }}
            >
              <Plus aria-hidden="true" />
              {c.newButton}
            </button>
          </>
        )}
      </SectionHead>
      {/* 1 сообщение на пустой экран: без номера «Черновиков нет» ничего не добавляет (T62). */}
      {blocked && idle && (
        <Empty title={c.noChannels} hint={c.noChannelsHint}>
          <SectionLink section="chat" view="numbers" name={t.chat.numbers} />
        </Empty>
      )}
      {blocked && !idle && (
        <p className="notice-warn">
          {c.noChannels} {c.noChannelsHint}{" "}
          <SectionLink section="chat" view="numbers" name={t.chat.numbers} />
        </p>
      )}
      {setup && !setup.can_work && <p className="muted">{c.readOnly}</p>}
      {chains && setup && <Chains setup={setup} />}
      {auto && !chains && setup && <AutoMessages setup={setup} />}
      {failed && <ErrorLine text={failed} onRetry={retry} />}
      {(auto ? !setup : !shown) && !failed && <p className="muted loading">{t.loading}</p>}
      {idle && !blocked && <Empty title={c.empty[view]} />}
      {!auto && shown && shown.items.length > 0 && (
        <div className="order-attention">
          {shown.items.map((row) => (
            <CampaignCard key={row.id} row={row} onOpen={() => setOpen(row.id)} />
          ))}
        </div>
      )}
      {!auto && shown && (
        <ListMore
          shown={shown.items.length}
          total={shown.counts[view] ?? 0}
          size={size}
          onMore={more}
          error={error}
          onRetry={retry}
        />
      )}
      {setup && editing && (
        <CampaignEditor
          setup={setup}
          campaign={editing === "new" ? null : editing}
          idea={editing === "new" ? idea : null}
          copy={editing === "new" ? copy : null}
          onClose={(saved) => {
            setEditing(null);
            setIdea(null);
            setTurn((value) => value + 1);
            if (saved) {
              goView("draft");
              setOpen(saved.id);
            }
          }}
        />
      )}
      {ideas && (
        <Suggestions
          onClose={() => setIdeas(false)}
          onUse={(row) => {
            setIdeas(false);
            setIdea(row);
            setCopy(null);
            setEditing("new");
          }}
        />
      )}
      {setup && open !== null && !editing && (
        <CampaignWindow
          key={open}
          campaignId={open}
          setup={setup}
          onEdit={(row) => setEditing(row)}
          onCopy={(row) => {
            setCopy(row);
            setEditing("new");
          }}
          onMoved={goView}
          onClose={() => {
            setOpen(null);
            setTurn((value) => value + 1);
          }}
        />
      )}
    </>
  );
}

// Сегменты от ИИ (S77): модель видит только числа, предложение — фильтр новой кампании.
function Suggestions(props: { onClose: () => void; onUse: (row: CampaignSuggestion) => void }) {
  const [rows, setRows] = useState<CampaignSuggestion[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run() {
    setBusy(true);
    setError("");
    try {
      setRows(await postJson<CampaignSuggestion[]>(`${API}/segments/suggest`, {}));
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  function where(row: CampaignSuggestion): string {
    const target = row.target;
    const kind = c.segments[target.segment] ?? target.segment;
    if (target.segment === "white_spot")
      return `${kind}: ${target.group} → ${target.group_without}`;
    return target.group ? `${kind}: ${target.group}` : kind;
  }

  return (
    <Modal title={c.suggestButton} wide onClose={props.onClose}>
      <div className="form">
        <p className="form-hint">{c.suggestHint}</p>
        <div className="toolbar">
          <button
            className="primary compact with-icon"
            type="button"
            disabled={busy}
            onClick={() => void run()}
          >
            <Sparkles aria-hidden="true" />
            {rows ? c.suggestAgain : c.suggestRun}
          </button>
        </div>
        {busy && <p className="muted">{c.suggestBusy}</p>}
        {error && <ErrorLine text={error} />}
        {rows && !busy && rows.length === 0 && <Empty title={c.suggestEmpty} />}
        {rows && rows.length > 0 && (
          <ul className="numbers suggestion-cards">
            {rows.map((row) => (
              <li key={where(row)} className="number-card">
                <header>
                  <b>{row.title || where(row)}</b>
                </header>
                <p className="muted">{where(row)}</p>
                {row.why && <p>{row.why}</p>}
                <p className="muted num">{c.suggestCounts(row.size, row.consent)}</p>
                <div className="version-actions">
                  <button className="ghost compact" type="button" onClick={() => props.onUse(row)}>
                    <Plus aria-hidden="true" />
                    {c.suggestUse}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Modal>
  );
}
