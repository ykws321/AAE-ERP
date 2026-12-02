import { useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { BonusRules as Rules } from "../types";
import { ErrorLine, Modal } from "../ui";

const API = "/api/v1/plans/rules";
const p = t.plans;
const FIELDS = ["sum_percent", "paid_percent", "new_client_amount", "threshold_percent"] as const;

// Правила бонуса (S53): директор задаёт ставки, все с разделом «Отчёты» видят их.
export default function BonusRules(props: {
  canEdit: boolean;
  onClose: (changed: boolean) => void;
}) {
  const [rules, setRules] = useState<Rules | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [changed, setChanged] = useState(false);

  useEffect(() => {
    let active = true;
    getJson<Rules>(API)
      .then((next) => active && setRules(next))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, []);

  async function save() {
    if (!rules) return;
    setBusy(true);
    setError("");
    try {
      const body = Object.fromEntries(
        FIELDS.map((key) => [key, rules[key].replace(/\s/g, "").replace(",", ".") || "0"]),
      );
      setRules(await postJson<Rules>(API, body));
      setSaved(true);
      setChanged(true);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={p.rulesTitle} onClose={() => props.onClose(changed)} sticky>
      <p className="muted">{p.rulesHint}</p>
      {!props.canEdit && <p className="muted">{p.rulesReadOnly}</p>}
      {rules &&
        FIELDS.map((key) => (
          <label className="settings-row plan-group" key={key}>
            <span>{p.rules[key]}</span>
            <input
              className="num"
              inputMode="decimal"
              disabled={!props.canEdit}
              value={rules[key]}
              onChange={(event) => {
                setRules({ ...rules, [key]: event.target.value });
                setSaved(false);
              }}
            />
          </label>
        ))}
      {error && <ErrorLine text={error} />}
      {saved && (
        <p className="muted" role="status">
          {p.rulesSaved}
        </p>
      )}
      {props.canEdit && (
        <div className="actions">
          <button className="primary compact" type="button" disabled={busy} onClick={save}>
            {p.rulesSave}
          </button>
        </div>
      )}
    </Modal>
  );
}
