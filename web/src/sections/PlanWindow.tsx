import { useEffect, useState } from "react";
import { Copy } from "lucide-react";
import { askFirst } from "../ask";
import { getJson, postJson } from "../api";
import { cleanMoney, cleanNumber, formatStamp, monthName } from "../format";
import { afterMove, freshText, problemText, useAgain } from "../hooks";
import { approvedLines, goalFacts, goalOf, planStatus } from "../plan";
import { formatMetric, planMonths } from "../reports";
import { t } from "../strings";
import { same, typedNow, windowSaved } from "../typed";
import type { PlanLine, PlanView } from "../types";
import { ErrorLine, Modal, MoneyInput, NoteLine, Reading } from "../ui";

const API = "/api/v1/plans";
const p = t.plans;

// План месяца (S53): РОП ставит цели по сотрудникам и группам товара, директор утверждает.
// Месяц выбирают в окне: план на январь составляют в декабре (T62, круг 77).
export default function PlanWindow(props: {
  month: string;
  today: string;
  onClose: (changed: boolean) => void;
}) {
  const [month, setMonth] = useState(props.month);
  const [changed, setChanged] = useState(false);

  async function move(next: string) {
    if (typedNow() && !(await askFirst(p.leaveMonth))) return;
    windowSaved();
    setMonth(next);
  }

  return (
    <Modal title={p.title(monthName(month))} onClose={() => props.onClose(changed)} wide sticky>
      <p className="muted">{p.hint}</p>
      <div className="toolbar fields">
        <label className="field compact-field">
          {p.month}
          <select value={month} onChange={(event) => void move(event.target.value)}>
            {planMonths(props.today, props.month).map((item) => (
              <option key={item} value={item}>
                {monthName(item)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <PlanForm key={month} month={month} today={props.today} onChanged={() => setChanged(true)} />
    </Modal>
  );
}

function PlanForm(props: { month: string; today: string; onChanged: () => void }) {
  const [data, setData] = useState<PlanView | null>(null);
  const [sums, setSums] = useState<Record<string, string>>({});
  const [news, setNews] = useState<Record<string, string>>({});
  const [groups, setGroups] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [note, setNote] = useState("");

  function fill(lines: PlanLine[]) {
    const pick = (metric: string, group: boolean) =>
      Object.fromEntries(
        lines
          .filter((line) => line.metric === metric && Boolean(line.group) === group)
          .map((line) => [group ? line.group : String(line.owner_id), String(Number(line.target))]),
      );
    setSums(pick("shipped_sum", false));
    setNews(pick("new_clients", false));
    setGroups(pick("shipped_sum", true));
  }

  function show(next: PlanView) {
    setData(next);
    fill(next.lines);
    // РОП убрал цель группы: директор видит её строку с пустым полем и утверждённой целью.
    const was = (approvedLines(next) ?? []).filter((line) => line.group);
    setGroups((now) => ({ ...Object.fromEntries(was.map((line) => [line.group, ""])), ...now }));
  }

  useEffect(() => {
    let active = true;
    getJson<PlanView>(`${API}/${props.month}`)
      .then((next) => active && show(next))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [props.month, again]);

  const url = `${API}/${props.month}`;
  async function run(work: () => Promise<PlanView>, done: (next: PlanView) => string) {
    setBusy(true);
    setError("");
    setNote("");
    try {
      const next = await work();
      show(next);
      windowSaved();
      setNote(done(next));
      props.onChanged();
    } catch (problem) {
      // План изменил другой человек, а здесь ничего не набрано: окно показывает свежий план.
      const fresh = await afterMove(problem, () => getJson<PlanView>(url));
      if (fresh) show(fresh);
      setError(fresh ? freshText(problem) : problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  function typedLines(): PlanLine[] {
    const lines: PlanLine[] = [];
    for (const [owner, value] of Object.entries(sums)) {
      if (cleanMoney(value)) {
        lines.push({
          owner_id: Number(owner),
          group: "",
          metric: "shipped_sum",
          target: cleanMoney(value),
        });
      }
    }
    for (const [owner, value] of Object.entries(news)) {
      if (cleanNumber(value)) {
        lines.push({
          owner_id: Number(owner),
          group: "",
          metric: "new_clients",
          target: cleanNumber(value),
        });
      }
    }
    for (const [group, value] of Object.entries(groups)) {
      if (cleanMoney(value))
        lines.push({ owner_id: null, group, metric: "shipped_sum", target: cleanMoney(value) });
    }
    return lines;
  }

  // Время правки плана, который человек видит. Плана ещё нет — null (D-236).
  const seen = data?.updated_at ?? null;
  const write = (lines: PlanLine[]) => postJson<PlanView>(url, { lines }, seen);
  const edit = data?.can_edit ?? false;
  const free = data ? data.groups.filter((group) => !(group in groups)) : [];
  const lines = typedLines();
  const key = (line: PlanLine) =>
    `${line.metric}|${line.owner_id ?? ""}|${line.group}|${Number(line.target)}`;
  const changed = edit && !same(lines.map(key).sort(), (data?.lines ?? []).map(key).sort());

  // Цели те же — план не меняется, и утверждение директора остаётся (T62, круг 119).
  function save() {
    if (!changed && lines.length > 0) {
      setError("");
      setNote(p.same);
      return;
    }
    void run(
      () => write(lines),
      (next) =>
        next.status === "none" ? p.removed : next.status === "approved" ? p.restored : p.saved,
    );
  }
  // Утверждают то, что стоит на экране: набранные и не записанные цели сначала пишутся (D-210).
  function approve() {
    if (changed && lines.length === 0) return save();
    void run(
      async () => {
        const next = changed ? await write(lines) : null;
        // Вернули утверждённые цели: план снова утверждён, второго решения не нужно.
        if (next?.status === "approved") return next;
        return postJson<PlanView>(`${url}/approve`, {}, next ? next.updated_at : seen);
      },
      () => p.approvedDone,
    );
  }

  const facts = (owner: number | null, group = "") => {
    const { last, was } = data
      ? goalFacts(data, props.today, lines, owner, group)
      : { last: "", was: "" };
    return (
      <>
        {was && <small className="plan-facts plan-was num">{was}</small>}
        {last && <small className="plan-facts num">{last}</small>}
      </>
    );
  };
  const whole = goalOf(lines, null);
  const steps = edit || (data?.can_approve ?? false);
  // Итог стоит у кнопок: список людей длинный, а директор утверждает сумму (T62, круг 77).
  const total = lines.some((line) => !line.group) && (
    <p className="plan-total num">
      {p.total(formatMetric("money", whole.sum), formatMetric("count", whole.clients))}
      {facts(null)}
    </p>
  );
  return (
    <>
      {!data && <Reading error={error} onRetry={retry} />}
      {data && (
        <div className="toolbar">
          <p className="muted">
            {p.status(planStatus(data))}
            {data.updated_by &&
              `\u00a0· ${p.updated(data.updated_by, formatStamp(data.updated_at))}`}
            {data.approved_by &&
              `\u00a0· ${p.approved(data.approved_by, formatStamp(data.approved_at))}`}
          </p>
          {/* Плана ещё нет: его начинают с целей прошлого месяца, а не с пустых полей. */}
          {edit && lines.length === 0 && data.before.length > 0 && (
            <button
              className="ghost compact"
              type="button"
              onClick={() => {
                fill(data.before);
                setNote(p.tookBefore);
              }}
            >
              <Copy aria-hidden="true" />
              {p.takeBefore}
            </button>
          )}
        </div>
      )}
      {data?.approved_lines && <p className="muted">{p.changedHint}</p>}
      {data && !edit && !data.can_approve && <p className="muted">{p.readOnly}</p>}
      {data && (
        <div className="settings-grid">
          <section className="card-part">
            <h3>{p.people}</h3>
            <div className="settings-row plan-row plan-head" aria-hidden="true">
              <span />
              <small>{p.sum}</small>
              <small>{p.newClients}</small>
            </div>
            {data.people.map((person) => (
              <div className="settings-row plan-row" key={person.id}>
                <span>{person.active === false ? t.chat.memberOff(person.name) : person.name}</span>
                <MoneyInput
                  disabled={!edit}
                  aria-label={`${p.sum}: ${person.name}`}
                  value={sums[person.id] ?? ""}
                  onChange={(value) => setSums({ ...sums, [person.id]: value })}
                />
                <input
                  className="num"
                  inputMode="numeric"
                  disabled={!edit}
                  aria-label={`${p.newClients}: ${person.name}`}
                  value={news[person.id] ?? ""}
                  onChange={(event) =>
                    setNews({ ...news, [person.id]: event.target.value.replace(/\D/g, "") })
                  }
                />
                {facts(person.id)}
              </div>
            ))}
            {!steps && total}
          </section>
          <section className="card-part">
            <h3>{p.groups}</h3>
            {!edit && Object.keys(groups).length === 0 && <p className="muted">{p.noGroups}</p>}
            {Object.keys(groups).map((group) => (
              <label className="settings-row plan-group" key={group}>
                <span>
                  {group}
                  {!data.groups.includes(group) && (
                    <small className="plan-gone">{p.groupGone}</small>
                  )}
                </span>
                <MoneyInput
                  disabled={!edit}
                  aria-label={`${p.sum}: ${group}`}
                  value={groups[group]}
                  onChange={(value) => setGroups({ ...groups, [group]: value })}
                />
                {facts(null, group)}
              </label>
            ))}
            {edit && free.length > 0 && (
              <select
                className="plan-add"
                aria-label={p.addGroup}
                value=""
                onChange={(event) => setGroups({ ...groups, [event.target.value]: "" })}
              >
                <option value="">{p.addGroup}</option>
                {free.map((group) => (
                  <option key={group} value={group}>
                    {group}
                  </option>
                ))}
              </select>
            )}
          </section>
        </div>
      )}
      {data && error && <ErrorLine text={error} />}
      <NoteLine note={note ? { ok: true, text: note } : null} />
      {data && steps && (
        <div className="actions">
          {total}
          {/* План ждёт решения: главный шаг — «Утвердить», сохранение второе. */}
          {edit && (
            <button
              className={data.can_approve ? "ghost compact" : "primary compact"}
              type="button"
              disabled={busy}
              onClick={save}
            >
              {p.save}
            </button>
          )}
          {data.can_approve && (
            <button className="primary compact" type="button" disabled={busy} onClick={approve}>
              {p.approve}
            </button>
          )}
        </div>
      )}
    </>
  );
}
