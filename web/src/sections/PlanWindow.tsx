import { useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { cleanNumber, formatStamp, monthName } from "../format";
import { afterMove, freshText, problemText, useAgain } from "../hooks";
import { t } from "../strings";
import { same, windowSaved } from "../typed";
import type { PlanLine, PlanView } from "../types";
import { ErrorLine, Modal, MoneyInput, Reading } from "../ui";

const API = "/api/v1/plans";
const p = t.plans;

// План месяца (S53): РОП ставит цели по сотрудникам и группам товара, директор утверждает.
export default function PlanWindow(props: { month: string; onClose: (changed: boolean) => void }) {
  const [data, setData] = useState<PlanView | null>(null);
  const [sums, setSums] = useState<Record<string, string>>({});
  const [news, setNews] = useState<Record<string, string>>({});
  const [groups, setGroups] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [note, setNote] = useState("");
  const [changed, setChanged] = useState(false);

  function show(next: PlanView) {
    const pick = (metric: string, group: boolean) =>
      Object.fromEntries(
        next.lines
          .filter((line) => line.metric === metric && Boolean(line.group) === group)
          .map((line) => [group ? line.group : String(line.owner_id), String(Number(line.target))]),
      );
    setData(next);
    setSums(pick("shipped_sum", false));
    setNews(pick("new_clients", false));
    setGroups(pick("shipped_sum", true));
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
  async function run(work: () => Promise<PlanView>, done: string) {
    setBusy(true);
    setError("");
    setNote("");
    try {
      show(await work());
      windowSaved();
      setNote(done);
      setChanged(true);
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
      if (cleanNumber(value)) {
        lines.push({
          owner_id: Number(owner),
          group: "",
          metric: "shipped_sum",
          target: cleanNumber(value),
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
      if (cleanNumber(value))
        lines.push({ owner_id: null, group, metric: "shipped_sum", target: cleanNumber(value) });
    }
    return lines;
  }

  // Время правки плана, который человек видит. Плана ещё нет — null (D-236).
  const seen = data?.updated_at ?? null;
  const write = (lines: PlanLine[]) => postJson<PlanView>(url, { lines }, seen);
  const save = () => void run(() => write(typedLines()), p.saved);
  // Утверждают то, что стоит на экране: набранные и не записанные цели сначала пишутся (D-210).
  function approve() {
    const lines = typedLines();
    const written = data?.lines ?? [];
    const key = (line: PlanLine) =>
      `${line.metric}|${line.owner_id ?? ""}|${line.group}|${Number(line.target)}`;
    const changed = edit && !same(lines.map(key).sort(), written.map(key).sort());
    void run(async () => {
      const at = changed ? (await write(lines)).updated_at : seen;
      return postJson<PlanView>(`${url}/approve`, {}, at);
    }, p.approvedDone);
  }

  const edit = data?.can_edit ?? false;
  const free = data ? data.groups.filter((group) => !(group in groups)) : [];
  return (
    <Modal
      title={p.title(monthName(props.month))}
      onClose={() => props.onClose(changed)}
      wide
      sticky
    >
      <p className="muted">{p.hint}</p>
      {!data && <Reading error={error} onRetry={retry} />}
      {data && (
        <p className="muted">
          {p.status(t.reports.planStatus[data.status] ?? data.status)}
          {data.updated_by && `\u00a0· ${p.updated(data.updated_by, formatStamp(data.updated_at))}`}
          {data.approved_by &&
            `\u00a0· ${p.approved(data.approved_by, formatStamp(data.approved_at))}`}
        </p>
      )}
      {data && !edit && <p className="muted">{p.readOnly}</p>}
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
              </div>
            ))}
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
      {note && (
        <p className="muted" role="status">
          {note}
        </p>
      )}
      {data && (edit || data.can_approve) && (
        <div className="actions">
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
    </Modal>
  );
}
