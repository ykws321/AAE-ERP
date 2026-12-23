import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { BadgeCheck, FlaskConical, Plus } from "lucide-react";
import { askFirst } from "../ask";
import type { Question } from "../ask";
import { getJson, postJson } from "../api";
import { formatMoment } from "../format";
import { problemText, useAgain } from "../hooks";
import { t } from "../strings";
import { windowSaved } from "../typed";
import type { AgentSkill, AgentSkills, AgentSkillVersion } from "../types";
import { ErrorLine, FaultLine, HeadAction, Modal, Reading } from "../ui";
import type { Fault } from "../ui";

const API = "/api/v1/agent/skills";
const p = t.agentPage;
const PARTS = ["cross", "task", "own"] as const;

// Вкладка «Скиллы» раздела «Агент» (S73): тексты скиллов с версиями и проба на 20 диалогах.
export default function AgentSkillsTab() {
  const [data, setData] = useState<AgentSkills | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [turn, setTurn] = useState(0);
  const [open, setOpen] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);

  useEffect(() => {
    let active = true;
    getJson<AgentSkills>(API)
      .then((answer) => {
        if (!active) return;
        setData(answer);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [turn, again]);

  if (!data) return <Reading error={error} onRetry={retry} />;
  return (
    <>
      {data.can_edit && (
        <HeadAction>
          <button className="primary compact" type="button" onClick={() => setAdding(true)}>
            <Plus aria-hidden="true" />
            {p.newSkill}
          </button>
        </HeadAction>
      )}
      {error && <ErrorLine text={error} onRetry={retry} />}
      {PARTS.map((part) => {
        const rows = data.items.filter((row) => row.part === part);
        if (!rows.length) return null;
        return (
          <section key={part} className="agent-part">
            <h2>{p.skillParts[part]}</h2>
            <ul className="numbers agent-cards">
              {rows.map((skill) => (
                <li key={skill.id} className="number-card">
                  <SkillCard skill={skill} />
                  <div className="actions">
                    <button
                      className="ghost compact"
                      type="button"
                      onClick={() => setOpen(skill.id)}
                    >
                      {p.history}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
      {open !== null && (
        <SkillWindow
          id={open}
          tasks={data.tasks}
          canEdit={data.can_edit}
          canActivate={data.can_activate}
          onClose={() => {
            setOpen(null);
            setTurn((value) => value + 1);
          }}
        />
      )}
      {adding && (
        <NewSkill
          onClose={(made) => {
            setAdding(false);
            setTurn((value) => value + 1);
            if (made) setOpen(made.id);
          }}
        />
      )}
    </>
  );
}

function SkillCard({ skill }: { skill: AgentSkill }) {
  const tasks = skill.tasks.map((key) => t.agentSkills[key] ?? key).join(", ");
  const where = skill.part === "own" ? p.skillOwnTasks : tasks ? p.skillTasks(tasks) : "";
  return (
    <>
      <header>
        <b>{skill.title}</b>
        <span className={`badge ${skill.active ? "state-working" : ""}`}>
          {skill.active ? p.skillVersion(skill.active) : p.skillNoActive}
        </span>
      </header>
      {where && <p className="muted">{where}</p>}
      {/* 1 версия видна в метке рядом с именем. */}
      {skill.versions > 1 && <p className="muted num">{p.skillVersions(skill.versions)}</p>}
    </>
  );
}

function SkillWindow(props: {
  id: number;
  tasks: string[];
  canEdit: boolean;
  canActivate: boolean;
  onClose: () => void;
}) {
  const [skill, setSkill] = useState<AgentSkill | null>(null);
  const [error, setError] = useState("");
  const [fault, setFault] = useState<Fault>(null);
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => {
    let active = true;
    getJson<AgentSkill>(`${API}/${props.id}`)
      .then((answer) => {
        if (!active) return;
        setSkill(answer);
        const working = answer.history?.find((row) => row.active) ?? answer.history?.[0];
        setText(working?.text ?? "");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.id, again]);

  async function send(at: string, path: string, body: object, ask?: Question) {
    if (ask && !(await askFirst(ask))) return;
    setBusy(true);
    setFault(null);
    try {
      setSkill(await postJson<AgentSkill>(path, body));
      return true;
    } catch (problem) {
      setFault({ at, text: problemText(problem) });
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function saveVersion(event: FormEvent) {
    event.preventDefault();
    if (!(await send("new", `${API}/${props.id}/versions`, { text, note }))) return;
    setNote("");
    windowSaved();
  }

  return (
    <Modal title={skill?.title ?? p.history} onClose={props.onClose} wide sticky>
      {!skill && <Reading error={error} onRetry={retry} />}
      {skill && (
        <div className="form">
          <p className="form-hint">{p.activateHint}</p>
          <ol className="skill-versions">
            {skill.history?.map((version) => (
              <VersionRow
                key={version.id}
                version={version}
                tasks={props.tasks.length ? props.tasks : skill.tasks}
                start={skill.tasks[0] ?? props.tasks[0] ?? ""}
                busy={busy}
                canEdit={props.canEdit}
                canActivate={props.canActivate}
                refused={<FaultLine fault={fault} at={String(version.id)} />}
                onProbe={(task) =>
                  void send(String(version.id), `${API}/versions/${version.id}/probe`, { task })
                }
                onActivate={() =>
                  void send(
                    String(version.id),
                    `${API}/versions/${version.id}/activate`,
                    {},
                    p.activateAsk,
                  )
                }
              />
            ))}
          </ol>
          {props.canEdit && (
            <form className="form skill-new-version" onSubmit={saveVersion}>
              <h3>{p.newVersion}</h3>
              <p className="form-hint">{p.newVersionHint}</p>
              <label className="field">
                {p.skillText}
                <textarea
                  rows={12}
                  required
                  maxLength={20000}
                  value={text}
                  onChange={(event) => setText(event.target.value)}
                />
              </label>
              <label className="field">
                {p.skillNote}
                <input
                  type="text"
                  maxLength={300}
                  value={note}
                  onChange={(event) => setNote(event.target.value)}
                />
                <small className="form-hint">{p.skillNoteHint}</small>
              </label>
              <FaultLine fault={fault} at="new" />
              <div className="actions">
                <button className="primary" type="submit" disabled={busy}>
                  {p.saveVersion}
                </button>
              </div>
            </form>
          )}
        </div>
      )}
    </Modal>
  );
}

function VersionRow(props: {
  version: AgentSkillVersion;
  tasks: string[];
  start: string;
  busy: boolean;
  canEdit: boolean;
  canActivate: boolean;
  refused: ReactNode;
  onProbe: (task: string) => void;
  onActivate: () => void;
}) {
  const { version } = props;
  const [task, setTask] = useState(props.start);
  const probe = version.probe;
  const running = probe?.state === "on";
  // Критичная ошибка в разборе пробы закрывает версии путь в работу.
  const done = probe !== null && probe.dialogs >= probe.of && !probe.reviews.critical;
  const canProbe = props.canEdit && !running && !version.was_active;
  const canActivate = props.canActivate && (version.was_active || done);
  const mark = version.active
    ? p.versionActive
    : version.was_active
      ? p.versionWasActive
      : probe
        ? p.probeState(probe.dialogs, probe.of)
        : p.versionDraft;
  return (
    <li className="skill-version">
      <header>
        <b>{p.skillVersion(version.number)}</b>
        <span className={`badge ${version.active ? "state-working" : ""}`}>{mark}</span>
      </header>
      <p className="muted">
        {p.versionBy(version.author, formatMoment(version.created_at))}
        {version.note ? `\u00a0· ${version.note}` : ""}
      </p>
      {probe && !version.active && (
        <p className="muted num">
          {p.probeReviews(
            probe.reviews.match ?? 0,
            probe.reviews.differs ?? 0,
            probe.reviews.critical ?? 0,
          )}
        </p>
      )}
      <details>
        <summary>{p.showText}</summary>
        <pre className="skill-text">{version.text}</pre>
      </details>
      {props.refused}
      {!version.active && (canProbe || canActivate) && (
        <div className="version-actions">
          {canProbe && (
            <>
              <label className="field compact-field">
                {p.probeTask}
                <select value={task} onChange={(event) => setTask(event.target.value)}>
                  {props.tasks.map((key) => (
                    <option key={key} value={key}>
                      {t.agentSkills[key] ?? key}
                    </option>
                  ))}
                </select>
              </label>
              <button
                className="ghost compact"
                type="button"
                disabled={props.busy || !task}
                onClick={() => props.onProbe(task)}
              >
                <FlaskConical aria-hidden="true" />
                {p.probeStart}
              </button>
            </>
          )}
          {canActivate && (
            <button
              className="primary compact"
              type="button"
              disabled={props.busy}
              onClick={props.onActivate}
            >
              <BadgeCheck aria-hidden="true" />
              {p.activate}
            </button>
          )}
        </div>
      )}
      {props.canEdit && !version.active && !version.was_active && !probe && (
        <p className="form-hint">{p.probeHint}</p>
      )}
    </li>
  );
}

function NewSkill(props: { onClose: (made: AgentSkill | null) => void }) {
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      props.onClose(await postJson<AgentSkill>(API, { title, text, note }));
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal title={p.newSkill} onClose={() => props.onClose(null)} wide sticky>
      <form className="form" onSubmit={save}>
        <label className="field">
          {p.skillTitle}
          <input
            type="text"
            required
            maxLength={120}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
          />
        </label>
        <label className="field">
          {p.skillText}
          <textarea
            rows={12}
            required
            maxLength={20000}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        <label className="field">
          {p.skillNote}
          <input
            type="text"
            maxLength={300}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        </label>
        <p className="form-hint">{p.newVersionHint}</p>
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary" type="submit" disabled={busy}>
            {p.saveVersion}
          </button>
        </div>
      </form>
    </Modal>
  );
}
