import { useContext, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { MessageCircle, Pencil, Plus, RotateCcw, Search, Send, Upload, X } from "lucide-react";
import { getJson, postJson, upload } from "../api";
import { DOT, cleanNumber, formatMoment } from "../format";
import { instagramHref, mailHref, placeHref, siteHref } from "../links";
import { problemText, refusal, useAgain, useDebounced, useList } from "../hooks";
import { OpenDialog } from "../nav";
import { useKept } from "../place";
import { emptyProspects } from "../prospects";
import { errorText, t } from "../strings";
import { windowSaved } from "../typed";
import { offerUndo } from "../undo";
import type {
  Prospect,
  ProspectCriteria,
  ProspectPage,
  ProspectRules,
  ProspectSetup,
} from "../types";
import {
  ActionMenu,
  Empty,
  ErrorLine,
  FaultLine,
  HeadAction,
  Modal,
  NoteLine,
  Reading,
} from "../ui";
import type { Fault } from "../ui";
import ClientName from "./ClientName";
import OutLink from "./OutLink";
import PhoneLink from "./PhoneLink";

const API = "/api/v1/prospects";
const p = t.prospects;

function rulesText(rules: ProspectRules | null, version: number | null): string {
  if (!rules) return "";
  const parts = [rules.cities || p.anyCity];
  if (rules.rubrics) parts.push(rules.rubrics);
  if (rules.min_rating !== null) parts.push(p.ruleRating(rules.min_rating));
  if (rules.min_reviews) parts.push(p.ruleReviews(rules.min_reviews));
  if (rules.min_followers) parts.push(p.ruleFollowers(rules.min_followers));
  if (rules.max_branches) parts.push(p.ruleBranches(rules.max_branches));
  if (rules.need_whatsapp) parts.push(p.ruleWhatsapp);
  if (version) parts.push(p.ruleVersion(version));
  return p.rules(parts);
}

// «Клиенты» → «Поиск компаний» (S78): критерии, файл 2ГИС, оценка и первое касание.
export default function Prospects() {
  const [setup, setSetup] = useState<ProspectSetup | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [turn, setTurn] = useState(0);
  const [criteria, setCriteria] = useKept<number | null>("prospects.criteria", null);
  const [state, setState] = useKept("prospects.state", "");
  const [fit, setFit] = useKept("prospects.fit", "");
  const [text, setText] = useKept("prospects.text", "");
  const [picked, setPicked] = useState<number[]>([]);
  const [shown, setShown] = useState<"criteria" | "new" | "upload" | "touch" | null>(null);
  const query = useDebounced(text.trim());

  useEffect(() => {
    let active = true;
    getJson<ProspectSetup>(`${API}/setup`)
      .then((answer) => {
        if (!active) return;
        setSetup(answer);
        setError("");
        setCriteria((value) => value ?? answer.criteria[0]?.id ?? null);
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn, again, setCriteria]);

  // Критерии ещё не выбраны: список пуст, запроса нет.
  const list = useList<Prospect, ProspectPage>(
    (offset) =>
      criteria === null
        ? Promise.resolve({ items: [], total: 0 })
        : getJson<ProspectPage>(`${API}/criteria/${criteria}/items`, {
            state,
            fit,
            q: query,
            offset,
          }),
    `${criteria}|${state}|${fit}|${query}`,
    // Шаг с карточкой перечитывает список на том же месте: с turn в ключе он прыгал вверх (T62).
    turn,
  );

  if (!setup) return <Reading error={error} onRetry={retry} />;
  const current = setup.criteria.find((row) => row.id === criteria) ?? null;
  const canPick = setup.can_touch && list.items.some((row) => row.state === "new" && row.fit);
  const refresh = () => {
    setPicked([]);
    setTurn((value) => value + 1);
  };
  const toggle = (id: number) =>
    setPicked((value) => (value.includes(id) ? value.filter((one) => one !== id) : [...value, id]));

  return (
    <>
      <div className="toolbar fields">
        {setup.criteria.length > 0 && (
          <label className="field compact-field">
            {p.criteria}
            <select
              value={criteria ?? ""}
              onChange={(event) => {
                setCriteria(Number(event.target.value));
                setPicked([]);
              }}
            >
              {setup.criteria.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {setup.can_manage && (
          <HeadAction>
            <button
              className={current ? "ghost with-icon" : "primary with-icon"}
              type="button"
              onClick={() => setShown("new")}
            >
              <Plus aria-hidden="true" />
              {p.newCriteria}
            </button>
          </HeadAction>
        )}
        {setup.can_manage && current && (
          <ActionMenu
            items={[
              { label: p.editCriteria, icon: Pencil, onPick: () => setShown("criteria") },
              { label: p.upload, icon: Upload, onPick: () => setShown("upload") },
            ]}
          />
        )}
      </div>
      {!current && (
        <Empty title={p.noCriteria} hint={setup.can_manage ? p.noCriteriaHint : p.noCriteriaRead} />
      )}
      {current && (
        <>
          <p className="muted hint-line">{rulesText(current.rules, current.version)}</p>
          <div className="toolbar">
            <label className="search">
              <Search aria-hidden="true" />
              <input
                type="search"
                value={text}
                placeholder={p.searchHint}
                aria-label={t.search}
                onChange={(event) => setText(event.target.value)}
              />
            </label>
            <select
              aria-label={p.allStates}
              value={state}
              onChange={(e) => setState(e.target.value)}
            >
              <option value="">{p.allStates}</option>
              {Object.entries(p.states).map(([key, title]) => (
                <option key={key} value={key}>
                  {title}
                </option>
              ))}
            </select>
            <select aria-label={p.allFit} value={fit} onChange={(e) => setFit(e.target.value)}>
              <option value="">{p.allFit}</option>
              <option value="yes">{p.fitYes}</option>
              <option value="no">{p.fitNo}</option>
            </select>
          </div>
          {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
          {!list.data && !list.error && <p className="muted loading">{t.loading}</p>}
          {list.data && (
            <p className="muted num">
              {[p.count(list.data.total), canPick && picked.length === 0 && p.pickHint]
                .filter(Boolean)
                .join(DOT)}
            </p>
          )}
          {list.data && list.data.total === 0 && (
            <Empty title={emptyProspects(Boolean(state || fit || query), setup.can_manage)} />
          )}
          <ul className="numbers prospect-cards" aria-busy={list.busy}>
            {list.items.map((row) => (
              <ProspectCard
                key={row.id}
                row={row}
                picked={picked.includes(row.id)}
                canPick={setup.can_touch}
                canReject={setup.can_manage}
                onPick={() => toggle(row.id)}
                onChange={(gone) => {
                  setPicked((value) => value.filter((id) => id !== gone));
                  setTurn((value) => value + 1);
                }}
              />
            ))}
          </ul>
          {list.data && list.items.length < list.data.total && (
            <button className="ghost more" type="button" disabled={list.busy} onClick={list.more}>
              {list.busy ? t.loading : t.more}
            </button>
          )}
          {/* Главный шаг стоит у края экрана, пока выбор есть: список длинный, кнопка вверху
              уезжала с глаз (T62, круг 77). */}
          {picked.length > 0 && (
            <div className="pick-bar" role="status">
              <button className="link" type="button" onClick={() => setPicked([])}>
                {p.unpick}
              </button>
              <button className="primary with-icon" type="button" onClick={() => setShown("touch")}>
                <Send aria-hidden="true" />
                {p.touch(picked.length)}
              </button>
            </div>
          )}
        </>
      )}
      {(shown === "criteria" || shown === "new") && (
        <CriteriaWindow
          criteria={shown === "criteria" ? current : null}
          onClose={(saved) => {
            setShown(null);
            if (saved) setCriteria(saved);
            refresh();
          }}
        />
      )}
      {shown === "upload" && current && (
        <UploadWindow criteria={current} onClose={() => (setShown(null), refresh())} />
      )}
      {shown === "touch" && (
        <TouchWindow
          ids={picked}
          channels={setup.channels}
          mark={setup.name_mark}
          onClose={(sent) => {
            setShown(null);
            if (sent) refresh();
          }}
        />
      )}
    </>
  );
}

function ProspectCard(props: {
  row: Prospect;
  picked: boolean;
  canPick: boolean;
  canReject: boolean;
  onPick: () => void;
  onChange: (id: number) => void;
}) {
  const { row } = props;
  const changed = () => props.onChange(row.id);
  const openDialog = useContext(OpenDialog);
  const [fault, setFault] = useState<Fault>(null);
  const [busy, setBusy] = useState(false);
  const ready = row.state === "new" && row.fit;
  const facts = [
    row.rating !== null ? p.facts.rating(row.rating) : "",
    row.reviews !== null ? p.facts.reviews(row.reviews) : "",
    row.followers !== null ? p.facts.followers(row.followers) : "",
    row.branches !== null ? p.facts.branches(row.branches) : "",
  ].filter(Boolean);

  // «Не подходит» и «Вернуть в список»: шаг в 1 нажатие с путём назад (D-237).
  async function move(step: "reject" | "restore") {
    setBusy(true);
    setFault(null);
    try {
      await postJson(`${API}/${row.id}/${step}`, {});
      if (step === "reject")
        offerUndo(
          t.undo.prospect(row.name),
          () => postJson(`${API}/${row.id}/restore`, {}),
          changed,
        );
      changed();
    } catch (problem) {
      setFault(refusal("reject", problem));
    }
    setBusy(false);
  }

  return (
    <li className={`number-card prospect-card${props.picked ? " picked" : ""}`}>
      <header>
        {props.canPick && ready ? (
          <label className="prospect-pick" title={p.pick}>
            <input
              type="checkbox"
              aria-label={`${p.pick}: ${row.name}`}
              checked={props.picked}
              onChange={props.onPick}
            />
            <b>{row.name}</b>
          </label>
        ) : (
          <b>{row.name}</b>
        )}
      </header>
      <p className="muted">{[row.city, row.rubric].filter(Boolean).join(DOT)}</p>
      {facts.length > 0 && <p className="num">{facts.join(DOT)}</p>}
      <p className="num">
        {(row.whatsapp || row.phone) && <PhoneLink phone={row.whatsapp || row.phone} />}
        {(row.whatsapp || row.phone) && row.instagram && DOT}
        {row.instagram && (
          <OutLink href={instagramHref(row.instagram)}>{`@${row.instagram}`}</OutLink>
        )}
      </p>
      {/* Подходит ли компания, видно на её сайте: CRM знала адрес и не показывала его. */}
      {row.site && (
        <p>
          <OutLink href={siteHref(row.site)}>{row.site.replace(/^https?:\/\/|\/$/gi, "")}</OutLink>
        </p>
      )}
      {row.email && (
        <p>
          <OutLink href={mailHref(row.email)}>{row.email}</OutLink>
        </p>
      )}
      {row.address && (
        <p>
          <OutLink href={placeHref(row.city, row.address)}>{row.address}</OutLink>
        </p>
      )}
      {!row.fit && row.reasons.length > 0 && (
        <p className="muted">
          {p.notFit(row.reasons.map((code) => p.reasons[code] ?? code).join(", "))}
        </p>
      )}
      <p className="badges">
        <span className={`badge${row.fit ? " state-working" : ""}`}>{p.score(row.score)}</span>
        <span className="badge">{p.states[row.state] ?? row.state}</span>
        {row.outcome && (
          <span className={`badge${row.outcome === "silent" ? "" : " state-working"}`}>
            {p.outcomes[row.outcome]}
          </span>
        )}
      </p>
      {row.state === "in_base" && row.client && (
        <p className="muted">
          {p.inBase} <ClientName id={row.client_id} name={row.client} />
        </p>
      )}
      {row.state === "sent" && row.touched_at && (
        <p className="muted">
          {p.touched(row.touched_by, formatMoment(row.touched_at))}
          {row.client_id && (
            <>
              <br />
              {p.leadCard} <ClientName id={row.client_id} name={row.client} />
            </>
          )}
        </p>
      )}
      <FaultLine fault={fault} at="reject" onFresh={changed} />
      {((openDialog && row.dialog_id) ||
        (props.canReject && ["new", "rejected"].includes(row.state))) && (
        <div className="version-actions">
          {openDialog && row.dialog_id && (
            <button
              className="ghost compact"
              type="button"
              onClick={() => openDialog(row.dialog_id as number)}
            >
              <MessageCircle aria-hidden="true" />
              {p.openChat}
            </button>
          )}
          {props.canReject && row.state === "new" && (
            <button
              className="ghost compact"
              type="button"
              disabled={busy}
              onClick={() => void move("reject")}
            >
              <X aria-hidden="true" />
              {p.reject}
            </button>
          )}
          {props.canReject && row.state === "rejected" && (
            <button
              className="ghost compact"
              type="button"
              disabled={busy}
              onClick={() => void move("restore")}
            >
              <RotateCcw aria-hidden="true" />
              {p.restore}
            </button>
          )}
        </div>
      )}
    </li>
  );
}

function numberOrNull(value: string): number | null {
  return value.trim() === "" ? null : Number(value);
}

function CriteriaWindow(props: {
  criteria: ProspectCriteria | null;
  onClose: (saved: number | null) => void;
}) {
  const start = props.criteria;
  const rules = start?.rules;
  const [full, setFull] = useState<ProspectCriteria | null>(null);
  const [name, setName] = useState(start?.name ?? "");
  const [cities, setCities] = useState(rules?.cities ?? "");
  const [rubrics, setRubrics] = useState(rules?.rubrics ?? "");
  const [rating, setRating] = useState(
    rules?.min_rating != null ? String(rules.min_rating).replace(".", ",") : "",
  );
  const [reviews, setReviews] = useState(String(rules?.min_reviews ?? 0));
  const [followers, setFollowers] = useState(String(rules?.min_followers ?? 0));
  const [branches, setBranches] = useState(rules?.max_branches ? String(rules.max_branches) : "");
  const [whatsapp, setWhatsapp] = useState(rules?.need_whatsapp ?? true);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!start) return;
    let active = true;
    getJson<ProspectCriteria>(`${API}/criteria/${start.id}`)
      .then((answer) => active && setFull(answer))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [start, again]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    const body = {
      name,
      cities,
      rubrics,
      min_rating: numberOrNull(cleanNumber(rating)),
      min_reviews: Number(reviews) || 0,
      min_followers: Number(followers) || 0,
      max_branches: numberOrNull(branches),
      need_whatsapp: whatsapp,
      note,
    };
    try {
      const saved = await postJson<ProspectCriteria>(
        start ? `${API}/criteria/${start.id}` : `${API}/criteria`,
        body,
      );
      props.onClose(saved.id);
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal
      title={start ? p.editCriteria : p.newCriteria}
      wide
      sticky
      onClose={() => props.onClose(null)}
    >
      <form className="form" onSubmit={save}>
        <label className="field">
          {p.name}
          <input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <div className="pair">
          <label className="field">
            {p.cities}
            <input maxLength={500} value={cities} onChange={(e) => setCities(e.target.value)} />
            <small className="form-hint">{p.citiesHint}</small>
          </label>
          <label className="field">
            {p.rubrics}
            <input maxLength={500} value={rubrics} onChange={(e) => setRubrics(e.target.value)} />
            <small className="form-hint">{p.rubricsHint}</small>
          </label>
        </div>
        <div className="pair">
          <label className="field">
            {p.minRating}
            <input inputMode="decimal" value={rating} onChange={(e) => setRating(e.target.value)} />
          </label>
          <label className="field">
            {p.minReviews}
            <input
              type="number"
              min={0}
              value={reviews}
              onChange={(e) => setReviews(e.target.value)}
            />
          </label>
        </div>
        <div className="pair">
          <label className="field">
            {p.minFollowers}
            <input
              type="number"
              min={0}
              value={followers}
              onChange={(e) => setFollowers(e.target.value)}
            />
            <small className="form-hint">{p.minFollowersHint}</small>
          </label>
          <label className="field">
            {p.maxBranches}
            <input
              type="number"
              min={1}
              value={branches}
              onChange={(e) => setBranches(e.target.value)}
            />
          </label>
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={whatsapp}
            onChange={(e) => setWhatsapp(e.target.checked)}
          />
          {p.needWhatsapp}
        </label>
        <label className="field">
          {p.note}
          <input maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
        <p className="form-hint">{p.versionHint}</p>
        {full?.history && full.history.length > 0 && (
          <section className="report-part">
            <h3>{p.history}</h3>
            <ol className="skill-versions">
              {full.history.map((row) => (
                <li key={row.version} className="skill-version">
                  <header>
                    <b>{p.ruleVersion(row.version)}</b>
                    <span className="muted">{formatMoment(row.created_at)}</span>
                  </header>
                  <p className="muted">{rulesText(row.rules, null)}</p>
                  {row.rules.note && <p>{row.rules.note}</p>}
                  <p className="num">
                    {p.historyHead
                      .slice(1)
                      .map((title, index) => {
                        const values = [
                          row.found,
                          row.fit,
                          row.in_base,
                          row.sent,
                          row.answered,
                          row.ordered,
                        ];
                        return `${title} ${values[index]}`;
                      })
                      .join(DOT)}
                  </p>
                </li>
              ))}
            </ol>
          </section>
        )}
        {error && <ErrorLine text={error} onRetry={start && !full ? retry : undefined} />}
        <div className="actions">
          <button className="primary" type="submit" disabled={busy}>
            {p.save}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function UploadWindow(props: { criteria: ProspectCriteria; onClose: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [city, setCity] = useState("");
  const [result, setResult] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function send(event: FormEvent) {
    event.preventDefault();
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const counts = await upload<{
        rows: number;
        added: number;
        again: number;
        in_base: number;
        fit: number;
      }>(`${API}/criteria/${props.criteria.id}/import`, file, { city });
      setResult(p.uploaded(counts.rows, counts.added, counts.again, counts.in_base, counts.fit));
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={p.uploadTitle} onClose={props.onClose}>
      <form className="form" onSubmit={send}>
        <p className="form-hint">{p.uploadHint}</p>
        <label className="field">
          {p.file}
          <input
            type="file"
            required
            accept=".xlsx,.csv"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </label>
        <label className="field">
          {p.fileCity}
          <input maxLength={80} value={city} onChange={(e) => setCity(e.target.value)} />
          <small className="form-hint">{p.fileCityHint}</small>
        </label>
        <NoteLine note={result ? { ok: true, text: result } : null} />
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary" type="submit" disabled={busy || !file}>
            {p.uploadRun}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function TouchWindow(props: {
  ids: number[];
  channels: ProspectSetup["channels"];
  mark: string;
  onClose: (sent: boolean) => void;
}) {
  const [channel, setChannel] = useState(props.channels[0]?.id ?? 0);
  const [text, setText] = useState(p.textStart);
  const [result, setResult] = useState<{ sent: number; skipped: Record<string, number> } | null>(
    null,
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function send(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      setResult(await postJson(`${API}/touch`, { ids: props.ids, channel_id: channel, text }));
      windowSaved();
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={p.touchTitle} wide sticky onClose={() => props.onClose(result !== null)}>
      <form className="form" onSubmit={send}>
        <p className="form-hint">{p.touchHint}</p>
        {props.channels.length === 0 && <p className="error">{p.noChannels}</p>}
        <label className="field">
          {p.channel}
          <select value={channel} onChange={(e) => setChannel(Number(e.target.value))}>
            {props.channels.map((row) => (
              <option key={row.id} value={row.id}>
                {p.channelLeft(row.title, row.used, row.limit)}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          {p.text}
          <textarea
            rows={5}
            required
            maxLength={1000}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <small className="form-hint">{p.textHint(props.mark)}</small>
        </label>
        {result && (
          <div role="status">
            <p>{p.sent(result.sent)}</p>
            {Object.entries(result.skipped).map(([code, count]) => (
              <p key={code} className="muted">
                {p.skippedLine(p.skipped[code] ?? errorText(code), count)}
              </p>
            ))}
          </div>
        )}
        {error && <ErrorLine text={error} />}
        <div className="actions">
          {/* Сообщения ушли: та же кнопка закрывает окно. */}
          <button
            className="primary"
            type={result ? "button" : "submit"}
            disabled={busy || props.channels.length === 0}
            onClick={result ? () => props.onClose(true) : undefined}
          >
            {result ? t.close : p.send(props.ids.length)}
          </button>
        </div>
      </form>
    </Modal>
  );
}
