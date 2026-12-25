import { useCallback, useContext, useEffect, useState } from "react";
import type { CSSProperties, FormEvent, ReactNode } from "react";
import { OctagonX, Pause, Pencil, Play, Plus, Power, Search } from "lucide-react";
import { askFirst } from "../ask";
import type { Question } from "../ask";
import { useViews, useStartView } from "../nav";
import { getJson, postJson } from "../api";
import { nameText } from "../dialogName";
import { DOT, formatCount, formatDate, formatMoment, quoted } from "../format";
import { problemText, useAgain, useDayTurn, useDebounced, useList, useTypedText } from "../hooks";
import { OpenDialog } from "../nav";
import { useKept } from "../place";
import { errorText, lastLine, t } from "../strings";
import { onlyChanged } from "../typed";
import type {
  AgentCost,
  AgentLaunch,
  AgentLaunches,
  AgentLearning,
  AgentLesson,
  AgentReadiness,
  AgentRun,
  AgentState,
  AgentStudy,
} from "../types";
import {
  Empty,
  ErrorLine,
  FaultLine,
  HeadAction,
  Modal,
  PageHint,
  Reading,
  SectionHead,
} from "../ui";
import type { Fault } from "../ui";
import { STUDY_POLL_MS, studyBusy } from "../study";
import StudyLine from "./StudyLine";
import { EffortField, ModelField } from "./EngineFields";
import AgentSkillsTab from "./AgentSkills";

const API = "/api/v1/agent";
const p = t.agentPage;

type Tab = "launches" | "skills" | "review" | "journal" | "learning" | "costs";

// Раздел «Агент»: «Стоп», запуски скиллов, скиллы с версиями (S73), разбор ответов, журнал,
// обучение и расход на модель ИИ.
export default function Agent() {
  const [state, setState] = useState<AgentState | null>(null);
  const [error, setError] = useState("");
  // «Повторить» — только для чтения: ошибка кнопки живёт отдельно и таймером не стирается.
  const [lost, setLost] = useState("");
  const [tab, setTab] = useStartView<Tab>("launches");
  const [turn, setTurn] = useState(0);
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(() => setTurn((value) => value + 1), []);
  useDayTurn(refresh);

  useEffect(() => {
    let active = true;
    getJson<AgentState>(`${API}/state`)
      .then((data) => {
        if (!active) return;
        setState(data);
        setLost("");
      })
      .catch((problem) => active && setLost(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn]);

  async function flip(stop: boolean) {
    if (!(await askFirst(stop ? p.stopAsk : p.resumeAsk))) return;
    setBusy(true);
    setError("");
    try {
      await postJson<AgentState>(`${API}/${stop ? "stop" : "resume"}`);
      refresh();
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const tabs: Tab[] = ["launches", "skills"];
  if (state?.can_review) tabs.push("review", "journal", "learning");
  if (state?.can_edit) tabs.push("costs");
  const pick = useCallback((key: string) => setTab(key as Tab), [setTab]);
  useViews(state ? tabs.map((key) => ({ key, label: p.tabs[key] })) : null, tab, pick);

  return (
    <>
      <SectionHead>
        {state && !state.stopped && state.can_stop && (
          <button
            className="ghost compact danger with-icon slim"
            type="button"
            title={p.stopHint}
            disabled={busy}
            onClick={() => void flip(true)}
          >
            <OctagonX aria-hidden="true" />
            {p.stop}
          </button>
        )}
        {state?.stopped && state.can_resume && (
          <button
            className="primary compact"
            type="button"
            disabled={busy}
            onClick={() => void flip(false)}
          >
            <Play aria-hidden="true" />
            {p.resume}
          </button>
        )}
      </SectionHead>
      {state && <StateLine state={state} />}
      {error && <ErrorLine text={error} />}
      {(lost || !state) && <Reading error={lost} onRetry={refresh} />}
      {state && tab === "launches" && (
        <Launches turn={turn} canStop={state.can_stop} onChange={refresh} />
      )}
      {state && tab === "skills" && <AgentSkillsTab />}
      {state && tab === "review" && <Runs todo />}
      {state && tab === "journal" && <Runs todo={false} />}
      {state && tab === "learning" && <Learning />}
      {state && tab === "costs" && <Costs />}
    </>
  );
}

function StateLine({ state }: { state: AgentState }) {
  if (state.stopped)
    return (
      <p className="alert-line" role="status">
        {p.stopped(formatMoment(state.stopped_at), state.stopped_by)}
      </p>
    );
  const working = state.learn + state.draft + state.auto > 0;
  return (
    <>
      <p className="muted num agent-state" role="status">
        {p.working(state.learn, state.draft, state.auto)}
      </p>
      {/* Запуск «Работает», а отвечать нечем: раньше раздел об этом молчал (T62, круг 120). */}
      {working && state.blocked && (
        <p className="alert-line" role="status">
          {p.silent} {errorText(state.blocked)}
        </p>
      )}
    </>
  );
}

// --- Запуски --------------------------------------------------------------------------

function Launches(props: { turn: number; canStop: boolean; onChange: () => void }) {
  const [data, setData] = useState<AgentLaunches | null>(null);
  const [error, setError] = useState("");
  const [fault, setFault] = useState<Fault>(null);
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<AgentLaunch | "new" | null>(null);

  useEffect(() => {
    let active = true;
    getJson<AgentLaunches>(`${API}/launches`)
      .then((answer) => {
        if (!active) return;
        setData(answer);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.turn, again]);

  async function act(launch: AgentLaunch, path: string, body: object = {}, ask?: Question) {
    if (ask && !(await askFirst(ask))) return;
    setBusy(true);
    setFault(null);
    try {
      await postJson(`${API}/launches/${launch.id}/${path}`, body);
      props.onChange();
    } catch (problem) {
      setFault({ at: String(launch.id), text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  if (!data) return <Reading error={error} onRetry={retry} />;
  return (
    <>
      {data.can_edit && (
        <HeadAction>
          <button className="primary compact" type="button" onClick={() => setEditing("new")}>
            <Plus aria-hidden="true" />
            {p.add}
          </button>
        </HeadAction>
      )}
      {error && <ErrorLine text={error} onRetry={retry} />}
      {data.items.length === 0 && (
        <Empty title={p.noLaunches} hint={data.can_edit ? p.noLaunchesHint : undefined} />
      )}
      <ul className="numbers agent-cards">
        {data.items.map((launch) => (
          <li key={launch.id} className="number-card">
            <LaunchCard launch={launch} canEdit={data.can_edit} />
            <div className="actions">
              {props.canStop && launch.state === "on" && (
                <button
                  className="ghost compact"
                  type="button"
                  disabled={busy}
                  onClick={() => void act(launch, "state", { state: "paused" })}
                >
                  <Pause aria-hidden="true" />
                  {p.pause}
                </button>
              )}
              {data.can_edit && launch.state === "paused" && (
                <button
                  className="ghost compact"
                  type="button"
                  disabled={busy}
                  onClick={() => void act(launch, "state", { state: "on" })}
                >
                  <Play aria-hidden="true" />
                  {p.goOn}
                </button>
              )}
              {data.can_edit && !launch.probe && (
                <button className="ghost compact" type="button" onClick={() => setEditing(launch)}>
                  <Pencil aria-hidden="true" />
                  {p.edit}
                </button>
              )}
              {data.can_edit && launch.state !== "off" && (
                <button
                  className="ghost compact danger"
                  type="button"
                  disabled={busy}
                  onClick={() => void act(launch, "state", { state: "off" }, p.turnOffAsk)}
                >
                  <Power aria-hidden="true" />
                  {p.turnOff}
                </button>
              )}
            </div>
            <FaultLine fault={fault} at={String(launch.id)} />
          </li>
        ))}
      </ul>
      <Readiness rows={data.readiness} cross={data.cross} />
      {editing && (
        <LaunchForm
          launch={editing === "new" ? null : editing}
          channels={data.channels}
          own={data.own}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            props.onChange();
          }}
        />
      )}
    </>
  );
}

const STATE_BADGE: Record<string, string> = {
  on: "state-working",
  paused: "state-failed",
  off: "",
};

function LaunchCard(props: { launch: AgentLaunch; canEdit: boolean }) {
  const { launch } = props;
  const openDialog = useContext(OpenDialog);
  const dialog = launch.pause_dialog_id;
  const limit = (value: number | null) => (value === null ? p.noLimit : String(value));
  const stats = launch.stats;
  return (
    <>
      <header>
        <b>{launch.name || (t.agentSkills[launch.skill] ?? launch.skill)}</b>
        <span className="badges">
          <span className="badge">{t.agentFunctions[launch.function] ?? launch.function}</span>
          <span className={`badge ${STATE_BADGE[launch.state] ?? ""}`}>
            {t.agentStates[launch.state] ?? launch.state}
          </span>
        </span>
      </header>
      {launch.state === "paused" && launch.reason && (
        <p className="pause-note" role="status">
          {t.agentPauses[launch.reason] ?? launch.reason}
          {launch.paused_at && ` ${formatMoment(launch.paused_at)}.`}
          {dialog !== null && (
            <>
              {" "}
              {p.pauseWho}{" "}
              {openDialog ? (
                <button className="link" type="button" onClick={() => openDialog(dialog)}>
                  {nameText(launch.pause_who)}
                </button>
              ) : (
                nameText(launch.pause_who)
              )}
              .
            </>
          )}
          {!props.canEdit && ` ${p.pauseOwner}`}
        </p>
      )}
      <dl>
        {launch.name && (
          <>
            <dt>{p.skill}</dt>
            <dd>{t.agentSkills[launch.skill] ?? launch.skill}</dd>
          </>
        )}
        {launch.skills.length > 0 && (
          <>
            <dt>{p.ownSkills}</dt>
            <dd>{launch.skills.map((row) => row.title).join(", ")}</dd>
          </>
        )}
        <dt>{p.circle}</dt>
        <dd>{t.agentCircles[launch.circle] ?? launch.circle}</dd>
        <dt>{p.channels}</dt>
        <dd>{launch.channels.join(", ") || p.allChannels}</dd>
        <dt>{p.hours}</dt>
        <dd>{t.agentHours[launch.hours] ?? launch.hours}</dd>
        {launch.function !== "learn" && (
          <>
            <dt>{p.maxMessagesShort}</dt>
            <dd className="num">{limit(launch.max_messages)}</dd>
          </>
        )}
        <dt>{p.volume}</dt>
        <dd className="num">{limit(launch.volume)}</dd>
        <dt>{p.dailyDialogs}</dt>
        <dd className="num">{launch.daily_dialogs}</dd>
        {launch.function === "auto" && (
          <>
            <dt>{p.intro}</dt>
            <dd>{launch.intro || p.introFromConsole}</dd>
            <dt>{p.onComplaint}</dt>
            <dd>{launch.stop_on_complaint ? p.pauseOnComplaint : p.goOnComplaint}</dd>
          </>
        )}
        <dt>{p.engine}</dt>
        <dd>
          {launch.model || launch.effort
            ? [
                launch.model || t.agent.efforts[""],
                launch.effort ? (t.agent.efforts[launch.effort] ?? launch.effort) : "",
              ]
                .filter(Boolean)
                .join(", ")
            : p.engineFromConsole}
        </dd>
        <dt>{p.author}</dt>
        <dd>{launch.created_by}</dd>
      </dl>
      <p className="muted num">
        {p.stats(stats.dialogs, stats.dialogs_today, stats.answers, stats.handoffs)}
      </p>
      {launch.function === "draft" && (
        <p className="muted num">{p.draftStats(stats.drafts_used, stats.drafts_clean)}</p>
      )}
    </>
  );
}

function percent(part: number, whole: number): string {
  return whole ? `${Math.round((part * 100) / whole)}\u00a0%` : "—";
}

// Таблица чисел: на компьютере — колонки, на телефоне — подписи у каждого числа.
// `words` — номера колонок с текстом: они стоят слева, числа — справа.
function Figures(props: { label: string; head: string[]; rows: ReactNode[][]; words?: number[] }) {
  const word = (column: number) => props.words?.includes(column);
  return (
    <div
      className="rows figures"
      role="table"
      aria-label={props.label}
      style={{ "--figure-columns": props.head.length - 1 } as CSSProperties}
    >
      <div className="rows-head" role="row">
        {props.head.map((title, column) => (
          <span role="columnheader" key={title} className={word(column) ? "word" : undefined}>
            {title}
          </span>
        ))}
      </div>
      {props.rows.map((cells, index) => (
        <div className="row" role="row" key={index}>
          {cells.map((cell, column) =>
            cell === "" ? (
              <span role="cell" key={column} className="blank" />
            ) : (
              <span
                role="cell"
                key={column}
                className={word(column) ? "word" : column ? "num" : undefined}
                data-title={column ? props.head[column] : undefined}
              >
                {typeof cell === "number" ? formatCount(cell) : cell}
              </span>
            ),
          )}
        </div>
      ))}
    </div>
  );
}

function Readiness({ rows, cross }: { rows: AgentReadiness[]; cross: string[] }) {
  return (
    <section className="agent-part">
      <h2>{p.cross}</h2>
      <p className="muted">{p.crossHint}</p>
      <ul className="cross-skills">
        {cross.map((code) => (
          <li key={code}>{p.crossNames[code] ?? code}</li>
        ))}
      </ul>
      <h2>{p.readiness}</h2>
      <p className="muted">{p.readinessHint}</p>
      <Figures
        label={p.readiness}
        head={p.readinessHead}
        rows={rows.map((row) => [
          t.agentSkills[row.skill] ?? row.skill,
          row.days,
          row.shadow,
          row.reviewed,
          percent(row.match, row.reviewed),
          row.critical_last50,
          row.drafts,
          percent(row.drafts_clean, row.drafts),
        ])}
      />
    </section>
  );
}

// Число в поле формы: пустое поле — «без предела».
function numberOrNull(value: string): number | null {
  return value.trim() === "" ? null : Number(value);
}

function LaunchForm(props: {
  launch: AgentLaunch | null;
  channels: { id: number; title: string }[];
  own: { id: number; title: string }[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const launch = props.launch;
  const [name, setName] = useState(launch?.name ?? "");
  const [own, setOwn] = useState<number[]>(launch?.skills.map((row) => row.id) ?? []);
  const [skill, setSkill] = useState(launch?.skill ?? Object.keys(t.agentSkills)[0]);
  const [kind, setKind] = useState(launch?.function ?? "learn");
  const [circle, setCircle] = useState(launch?.circle ?? "all");
  const [picked, setPicked] = useState<number[]>(launch?.channel_ids ?? []);
  const [hours, setHours] = useState(launch?.hours ?? "always");
  const [maxMessages, setMaxMessages] = useState(String(launch?.max_messages ?? ""));
  const [volume, setVolume] = useState(String(launch?.volume ?? ""));
  const [daily, setDaily] = useState(String(launch?.daily_dialogs ?? 30));
  const [intro, setIntro] = useState(launch?.intro ?? "");
  const [model, setModel] = useState(launch?.model ?? "");
  const [effort, setEffort] = useState(launch?.effort ?? "");
  const [stopOnComplaint, setStopOnComplaint] = useState(launch?.stop_on_complaint ?? true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  function toggle(id: number) {
    setPicked((value) => (value.includes(id) ? value.filter((one) => one !== id) : [...value, id]));
  }

  const body = {
    name,
    skill_ids: own,
    skill,
    function: kind,
    circle,
    channel_ids: picked,
    hours,
    max_messages: numberOrNull(maxMessages),
    volume: numberOrNull(volume),
    daily_dialogs: Number(daily) || 0,
    intro,
    stop_on_complaint: stopOnComplaint,
    model,
    effort,
  };
  const [opened] = useState(body);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const path = launch ? `${API}/launches/${launch.id}` : `${API}/launches`;
      await postJson(path, launch ? onlyChanged(body, opened) : body);
      props.onSaved();
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal title={launch ? p.formEdit : p.formNew} onClose={props.onClose} wide sticky>
      <form className="form" onSubmit={save}>
        <label className="field">
          {p.name}
          <input
            type="text"
            maxLength={80}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <small className="form-hint">{p.nameHint}</small>
        </label>
        <div className="pair">
          <label className="field">
            {p.skill}
            <select value={skill} onChange={(event) => setSkill(event.target.value)}>
              {Object.entries(t.agentSkills).map(([key, title]) => (
                <option key={key} value={key}>
                  {title}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            {p.circle}
            <select value={circle} onChange={(event) => setCircle(event.target.value)}>
              {Object.entries(t.agentCircles).map(([key, title]) => (
                <option key={key} value={key}>
                  {title}
                </option>
              ))}
            </select>
            <small className="form-hint">{p.circleHints[circle]}</small>
          </label>
        </div>
        <fieldset className="checks">
          <legend>{p.function}</legend>
          {Object.entries(t.agentFunctions).map(([key, title]) => (
            <label key={key} className="choice">
              <input
                type="radio"
                name="function"
                checked={kind === key}
                onChange={() => setKind(key)}
              />
              <span>
                <b>{title}</b>
                <small>{p.functionHints[key]}</small>
              </span>
            </label>
          ))}
        </fieldset>
        {kind !== "learn" && <p className="form-hint">{p.writesNote}</p>}
        <fieldset className="checks">
          <legend>{p.ownSkills}</legend>
          {props.own.map((row) => (
            <label key={row.id}>
              <input
                type="checkbox"
                checked={own.includes(row.id)}
                onChange={() =>
                  setOwn((value) =>
                    value.includes(row.id)
                      ? value.filter((one) => one !== row.id)
                      : [...value, row.id],
                  )
                }
              />
              {row.title}
            </label>
          ))}
          <p className="form-hint">{props.own.length ? p.ownSkillsHint : p.noOwnSkills}</p>
        </fieldset>
        <fieldset className="checks">
          <legend>{p.channels}</legend>
          {props.channels.map((channel) => (
            <label key={channel.id}>
              <input
                type="checkbox"
                checked={picked.includes(channel.id)}
                onChange={() => toggle(channel.id)}
              />
              {channel.title}
            </label>
          ))}
          <p className="form-hint">{p.channelsHint}</p>
        </fieldset>
        <div className="pair">
          <label className="field">
            {p.hours}
            <select value={hours} onChange={(event) => setHours(event.target.value)}>
              {Object.entries(t.agentHours).map(([key, title]) => (
                <option key={key} value={key}>
                  {title}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            {p.dailyDialogs}
            <input
              type="number"
              min={1}
              max={1000}
              required
              value={daily}
              onChange={(event) => setDaily(event.target.value)}
            />
          </label>
        </div>
        <div className="pair">
          {kind !== "learn" && (
            <label className="field">
              {p.maxMessages}
              <input
                type="number"
                min={1}
                max={50}
                value={maxMessages}
                onChange={(event) => setMaxMessages(event.target.value)}
              />
            </label>
          )}
          <label className="field">
            {p.volume}
            <input
              type="number"
              min={1}
              max={10000}
              value={volume}
              onChange={(event) => setVolume(event.target.value)}
            />
          </label>
        </div>
        <p className="form-hint">{p.limitHint}</p>
        {kind === "auto" && (
          <>
            <label className="field">
              {p.intro}
              <input
                type="text"
                maxLength={200}
                value={intro}
                onChange={(event) => setIntro(event.target.value)}
              />
            </label>
            <p className="form-hint">{p.introHint}</p>
            <label className="check">
              <input
                type="checkbox"
                checked={stopOnComplaint}
                onChange={(event) => setStopOnComplaint(event.target.checked)}
              />
              {p.stopOnComplaint}
            </label>
          </>
        )}
        <div className="pair">
          <ModelField
            id="launch-models"
            value={model}
            onChange={setModel}
            placeholder={p.engineFromConsole}
          />
          <EffortField value={effort} onChange={setEffort} inherit={p.engineFromConsole} />
        </div>
        <p className="form-hint">{p.engineHint}</p>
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

// --- Разбор и журнал ------------------------------------------------------------------

type RunsPage = { items: AgentRun[]; total: number };

function runReason(run: AgentRun): string {
  if (!run.reason) return "";
  if (run.status === "blocked") return t.agentVerdicts[run.reason] ?? run.reason;
  return t.draftReasons[run.reason] ?? errorText(run.reason);
}

function Runs({ todo }: { todo: boolean }) {
  const [status, setStatus] = useKept("runs.status", "");
  const [skill, setSkill] = useKept("runs.skill", "");
  const [review, setReview] = useKept("runs.review", "");
  const [query, setQuery] = useKept("runs.query", "");
  const late = useDebounced(query);
  const list = useList<AgentRun, RunsPage>(
    (offset) =>
      getJson<RunsPage>(`${API}/runs`, {
        review: todo ? "todo" : review,
        status,
        skill,
        q: late,
        offset,
      }),
    `${todo}|${status}|${skill}|${review}|${late}`,
  );
  const [changed, setChanged] = useState<Record<number, AgentRun>>({});
  const total = list.data?.total ?? 0;
  const filtered = Boolean(status || skill || review || late);

  return (
    <>
      {todo ? (
        <PageHint text={p.todoHint} />
      ) : (
        <div className="toolbar">
          <label className="search">
            <Search aria-hidden="true" />
            <input
              type="search"
              aria-label={p.searchRuns}
              placeholder={p.searchRuns}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <select
            aria-label={p.allStatuses}
            value={status}
            onChange={(event) => setStatus(event.target.value)}
          >
            <option value="">{p.allStatuses}</option>
            {Object.entries(t.agentRuns).map(([key, title]) => (
              <option key={key} value={key}>
                {title}
              </option>
            ))}
          </select>
          <select
            aria-label={p.allSkills}
            value={skill}
            onChange={(event) => setSkill(event.target.value)}
          >
            <option value="">{p.allSkills}</option>
            {Object.entries(t.agentSkills).map(([key, title]) => (
              <option key={key} value={key}>
                {title}
              </option>
            ))}
          </select>
          <select
            aria-label={p.allReviews}
            value={review}
            onChange={(event) => setReview(event.target.value)}
          >
            <option value="">{p.allReviews}</option>
            {Object.entries(t.agentReviews).map(([key, title]) => (
              <option key={key} value={key}>
                {title}
              </option>
            ))}
            <option value="noted">{p.noted}</option>
          </select>
          {list.data && <span className="count num">{p.found(total)}</span>}
        </div>
      )}
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {list.data && total === 0 && (
        <Empty title={todo ? p.noTodo : filtered ? p.nothingFound : p.noRuns} />
      )}
      <ul className="agent-runs">
        {list.items.map((item) => {
          const run = changed[item.id] ?? item;
          return (
            <RunCard
              key={run.id}
              run={run}
              onReviewed={(next) => setChanged((value) => ({ ...value, [next.id]: next }))}
            />
          );
        })}
      </ul>
      {list.items.length < total && (
        <button className="ghost more" type="button" disabled={list.busy} onClick={list.more}>
          {list.busy ? t.loading : t.more}
        </button>
      )}
      {!list.data && !list.error && <p className="muted loading">{t.loading}</p>}
    </>
  );
}

function RunCard(props: { run: AgentRun; onReviewed: (run: AgentRun) => void }) {
  const { run, onReviewed } = props;
  const openDialog = useContext(OpenDialog);
  const [note, setNote] = useState(run.review_note);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const reason = runReason(run);
  // Красным — только отказ контролёра и ошибка. Передача человеку — обычный итог.
  const bad = run.status === "blocked" || run.status === "failed";

  async function review(value: string) {
    const ask = run.probe ? p.criticalProbeAsk : p.criticalAsk;
    if (value === "critical" && !(await askFirst(ask))) return;
    setBusy(true);
    try {
      onReviewed(await postJson<AgentRun>(`${API}/runs/${run.id}/review`, { review: value, note }));
      setError("");
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="agent-run">
      <header>
        {openDialog ? (
          <button className="link" type="button" onClick={() => openDialog(run.dialog_id)}>
            {nameText(run.who)}
          </button>
        ) : (
          <b>{nameText(run.who)}</b>
        )}
        <span className="muted num">{formatMoment(run.created_at)}</span>
        <span className="badges">
          <span className="badge">{t.agentSkills[run.skill] ?? run.skill}</span>
          {run.probe && (
            <span className="badge">{p.probeBadge(run.probe.title, run.probe.number)}</span>
          )}
          <span className={`badge run-${run.status}`}>{t.agentRuns[run.status] ?? run.status}</span>
          {run.review && (
            <span className={`badge review-${run.review}`}>
              {p.reviewed(t.agentReviews[run.review] ?? run.review, run.reviewed_by)}
            </span>
          )}
        </span>
      </header>
      <dl>
        <dt>{p.client}</dt>
        <dd>{lastLine(run.client_text, run.client_kind ?? "")}</dd>
        <dt>{p.answer}</dt>
        <dd>{run.text || p.noAnswer}</dd>
        {run.status === "sent" && (
          <>
            <dt>{p.delivery}</dt>
            <dd>
              {run.delivery === "cancelled"
                ? p.cancelled
                : (t.chatStatus[run.delivery] ?? run.delivery)}
            </dd>
          </>
        )}
        {reason && (
          <>
            <dt />
            <dd className={bad ? "run-reason bad" : "run-reason"}>{reason}</dd>
          </>
        )}
        {run.note && (
          <>
            <dt>{p.note}</dt>
            <dd>{run.note}</dd>
          </>
        )}
        {run.files.length > 0 && (
          <>
            <dt>{p.files}</dt>
            <dd>{run.files.map((file) => quoted(file.title)).join(", ")}</dd>
          </>
        )}
        {run.function === "learn" && (
          <>
            <dt>{p.human}</dt>
            <dd>{run.human_text || p.noHuman}</dd>
          </>
        )}
        {run.review_note && (
          <>
            <dt>{p.reviewComment}</dt>
            <dd>{run.review_note}</dd>
          </>
        )}
        {run.lesson_state && (
          <>
            <dt>{p.lesson}</dt>
            <dd>
              <span className={`badge lesson-${run.lesson_state}`}>
                {t.lessonStates[run.lesson_state] ?? run.lesson_state}
              </span>{" "}
              {run.lesson_text}
            </dd>
          </>
        )}
      </dl>
      {run.status !== "failed" && (
        <div className="agent-review">
          <label className="field">
            {p.reviewNote}
            <input
              type="text"
              maxLength={300}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
            <small className="form-hint">{p.reviewNoteHint}</small>
          </label>
          <div className="actions">
            {Object.entries(t.agentReviews).map(([key, title]) => (
              <button
                key={key}
                type="button"
                className={key === "critical" ? "ghost compact danger" : "ghost compact"}
                aria-pressed={run.review === key}
                disabled={busy}
                onClick={() => void review(key)}
              >
                {title}
              </button>
            ))}
          </div>
          {error && <ErrorLine text={error} />}
        </div>
      )}
    </li>
  );
}

// --- Обучение -------------------------------------------------------------------------

const l = t.learning;
type LessonsPage = { items: AgentLesson[]; total: number };

function Learning() {
  const [data, setData] = useState<AgentLearning | null>(null);
  const [error, setError] = useState("");
  const [turn, setTurn] = useState(0);
  const [state, setState] = useKept("lessons.state", "");
  const refresh = useCallback(() => setTurn((value) => value + 1), []);

  useEffect(() => {
    let active = true;
    getJson<AgentLearning>(`${API}/learning`)
      .then((next) => {
        if (!active) return;
        setData(next);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn]);

  const busy = data ? studyBusy(data.studies) : false;
  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(refresh, STUDY_POLL_MS);
    return () => window.clearInterval(timer);
  }, [busy, refresh]);

  const [changed, setChanged] = useState<Record<number, AgentLesson>>({});
  const list = useList<AgentLesson, LessonsPage>(
    async (offset) => {
      const page = await getJson<LessonsPage>(`${API}/lessons`, { state, offset });
      // Свежий список главнее: иначе своя старая правка закрыла бы решение другого человека.
      if (offset === 0) setChanged({});
      return page;
    },
    state,
    turn,
  );
  // Числа в отборе идут за решениями: «Ждут решения (3)» стояло и после третьего (T62, круг 121).
  function decided(was: AgentLesson, next: AgentLesson) {
    setChanged((value) => ({ ...value, [next.id]: next }));
    setData((value) => {
      if (!value || was.state === next.state) return value;
      const { lessons } = value;
      const left = Math.max((lessons[was.state] ?? 0) - 1, 0);
      const more = (lessons[next.state] ?? 0) + 1;
      return { ...value, lessons: { ...lessons, [was.state]: left, [next.state]: more } };
    });
  }
  const total = list.data?.total ?? 0;
  if (!data)
    return error ? (
      <ErrorLine text={error} onRetry={refresh} />
    ) : (
      <p className="muted loading">{t.loading}</p>
    );
  const chat = data.examples.chat ?? 0;
  const draft = data.examples.draft ?? 0;

  return (
    <>
      <section className="learning">
        <h2>{l.studyTitle}</h2>
        <p className="muted">{l.studyHint}</p>
        <p className="num">
          {l.counts(formatCount(chat + draft), formatCount(chat), formatCount(draft))}
        </p>
        {error && <ErrorLine text={error} onRetry={refresh} />}
        <ul className="study-list">
          {data.studies.map((study) => (
            <StudyCard
              key={study.channel_id}
              study={study}
              canEdit={data.can_edit}
              onChange={refresh}
            />
          ))}
        </ul>
      </section>
      <section className="learning">
        <h2>{l.lessonsTitle}</h2>
        <p className="muted">{l.lessonsHint}</p>
        <div className="toolbar">
          <select
            aria-label={l.stateFilter}
            value={state}
            onChange={(event) => setState(event.target.value)}
          >
            <option value="">{l.allStates}</option>
            {Object.entries(t.lessonStates).map(([key, title]) => (
              <option key={key} value={key}>
                {title} ({formatCount(data.lessons[key] ?? 0)})
              </option>
            ))}
          </select>
          {list.data && <span className="count num">{l.found(formatCount(total))}</span>}
        </div>
        {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
        {list.data && total === 0 && <Empty title={state ? l.nothingFound : l.noLessons} />}
        <ul className="agent-runs">
          {list.items.map((item) => {
            const lesson = changed[item.id] ?? item;
            return (
              <LessonCard
                key={lesson.id}
                lesson={lesson}
                canEdit={data.can_edit}
                onChange={(next) => decided(lesson, next)}
              />
            );
          })}
        </ul>
        {list.items.length < total && (
          <button className="ghost more" type="button" disabled={list.busy} onClick={list.more}>
            {list.busy ? t.loading : t.more}
          </button>
        )}
        {!list.data && !list.error && <p className="muted loading">{t.loading}</p>}
      </section>
    </>
  );
}

function StudyCard(props: { study: AgentStudy; canEdit: boolean; onChange: () => void }) {
  const { study } = props;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const digest = t.studyDigests[study.digest || "none"];

  async function act(path: "study" | "digest") {
    if (path === "study" && study.state === "done" && !(await askFirst(l.restudyAsk))) return;
    setBusy(true);
    try {
      await postJson<AgentStudy>(`${API}/learning/${study.channel_id}/${path}`);
      setError("");
      props.onChange();
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="study-card">
      <b>{study.title}</b>
      {study.state ? <StudyLine study={study} /> : <p className="muted">{l.notStudied}</p>}
      {study.state === "done" && digest && <p className="muted">{digest}</p>}
      {study.summary && (
        <>
          <h3>{l.summary}</h3>
          <p>{study.summary}</p>
        </>
      )}
      {study.files.length > 0 && (
        <>
          <h3>{l.files}</h3>
          <ul className="file-counts">
            {study.files.map((file) => (
              <li key={`${file.kind}|${file.name}`} className="num">
                {l.fileLine(
                  t.messageKinds[file.kind] ?? file.kind,
                  file.name,
                  formatCount(file.count),
                )}
              </li>
            ))}
          </ul>
        </>
      )}
      {props.canEdit && study.state !== "run" && (
        <div className="actions">
          <button
            className="ghost compact"
            type="button"
            disabled={busy}
            onClick={() => void act("study")}
          >
            {study.state === "done" ? l.restudy : l.study}
          </button>
          {study.state === "done" && (study.digest === "no_key" || study.digest === "failed") && (
            <button
              className="ghost compact"
              type="button"
              disabled={busy}
              onClick={() => void act("digest")}
            >
              {l.digest}
            </button>
          )}
        </div>
      )}
      {error && <ErrorLine text={error} />}
    </li>
  );
}

function LessonCard(props: {
  lesson: AgentLesson;
  canEdit: boolean;
  onChange: (lesson: AgentLesson) => void;
}) {
  const { lesson } = props;
  const [text, setText] = useTypedText(`lesson:${lesson.id}`, lesson.text);
  const [editing, setEditing] = useState(text !== lesson.text);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function save(body: { text?: string; state?: string }) {
    setBusy(true);
    try {
      props.onChange(await postJson<AgentLesson>(`${API}/lessons/${lesson.id}`, body));
      setText(null);
      setEditing(false);
      setError("");
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void save({ text });
  }

  const shown =
    lesson.text || (lesson.state === "wait" ? l.waiting : lesson.state === "empty" ? l.empty : "");
  return (
    <li className="agent-run">
      <header>
        <span className="badge">
          {lesson.skill ? (t.agentSkills[lesson.skill] ?? lesson.skill) : l.forAllSkills}
        </span>
        <span className={`badge lesson-${lesson.state}`}>
          {t.lessonStates[lesson.state] ?? lesson.state}
        </span>
        {lesson.state === "held" && lesson.topic && (
          <span className="badge">{t.lessonTopics[lesson.topic] ?? lesson.topic}</span>
        )}
        <span className="muted">{t.lessonSources[lesson.source] ?? lesson.source}</span>
        <span className="muted num">{formatMoment(lesson.created_at)}</span>
        {lesson.switched_by && (lesson.state === "on" || lesson.state === "off") && (
          <span className="muted num">
            {l.switched[lesson.state](lesson.switched_by, formatMoment(lesson.switched_at))}
          </span>
        )}
      </header>
      {editing ? (
        <form className="form" onSubmit={submit}>
          <label className="field">
            {l.lessonText}
            <textarea
              rows={3}
              maxLength={300}
              value={text}
              onChange={(event) => setText(event.target.value)}
              required
            />
          </label>
          <div className="actions">
            <button
              className="ghost compact"
              type="button"
              disabled={busy}
              onClick={() => {
                setText(null);
                setEditing(false);
              }}
            >
              {l.cancel}
            </button>
            <button className="primary compact" type="submit" disabled={busy}>
              {l.save}
            </button>
          </div>
        </form>
      ) : (
        <p className={lesson.text ? "lesson-text" : "muted"}>{shown}</p>
      )}
      <dl>
        {lesson.comment && (
          <>
            <dt>{l.comment}</dt>
            <dd>
              {lesson.comment}
              {lesson.author && (
                <span className="muted">
                  {DOT}
                  {lesson.author}
                </span>
              )}
            </dd>
          </>
        )}
        {lesson.situation && (
          <>
            <dt>{l.situation}</dt>
            <dd>{lesson.situation}</dd>
          </>
        )}
        {lesson.answer && (
          <>
            <dt>{l.answer}</dt>
            <dd>{lesson.answer}</dd>
          </>
        )}
        {lesson.edited && (
          <>
            <dt />
            <dd className="muted">{l.edited}</dd>
          </>
        )}
      </dl>
      {props.canEdit && !editing && (
        <div className="actions">
          <button
            className="ghost compact with-icon"
            type="button"
            disabled={busy}
            onClick={() => setEditing(true)}
          >
            <Pencil aria-hidden="true" />
            {l.edit}
          </button>
          {lesson.state === "on" && (
            <button
              className="ghost compact"
              type="button"
              disabled={busy}
              onClick={() => void save({ state: "off" })}
            >
              {l.turnOff}
            </button>
          )}
          {lesson.text && lesson.state !== "on" && (
            <button
              className="primary compact"
              type="button"
              disabled={busy}
              onClick={() => void save({ state: "on" })}
            >
              {lesson.state === "held" ? l.accept : l.turnOn}
            </button>
          )}
        </div>
      )}
      {error && <ErrorLine text={error} />}
    </li>
  );
}

// --- Расход ---------------------------------------------------------------------------

function Costs() {
  const [rows, setRows] = useState<AgentCost[] | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let active = true;
    getJson<AgentCost[]>(`${API}/costs`)
      .then((data) => active && setRows(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [again]);

  if (!rows) return <Reading error={error} onRetry={retry} />;
  const sum = (pick: (row: AgentCost) => number) => rows.reduce((all, row) => all + pick(row), 0);
  const own: Record<string, string> = { button: p.button, learning: p.learningCost };
  const name = (skill: string) => own[skill] ?? t.agentSkills[skill] ?? skill;
  return (
    <section>
      <p className="muted">{p.costsHint}</p>
      {rows.length === 0 ? (
        <Empty title={p.noCosts} />
      ) : (
        <Figures
          label={p.tabs.costs}
          head={p.costsHead}
          words={[1]}
          rows={[
            ...rows.map((row) => [
              name(row.skill),
              formatDate(row.day),
              row.calls,
              row.tokens_in,
              row.tokens_out,
            ]),
            [
              p.total,
              "",
              sum((row) => row.calls),
              sum((row) => row.tokens_in),
              sum((row) => row.tokens_out),
            ],
          ]}
        />
      )}
    </section>
  );
}
