import { Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { formatStamp } from "../format";
import { problemText, useAgain } from "../hooks";
import { t } from "../strings";
import type { ForecastAnalysis } from "../types";
import { ErrorLine, Reading } from "../ui";

const r = t.reports;
const API = "/api/v1/reports/forecast/analysis";

// Разбор ИИ по прогнозу компании (S57): по кнопке, 1 разбор в день.
export default function ForecastAnalysisBlock() {
  const [data, setData] = useState<ForecastAnalysis | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    getJson<ForecastAnalysis>(API)
      .then((found) => active && setData(found))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [again]);

  async function ask() {
    setBusy(true);
    setError("");
    try {
      setData(await postJson<ForecastAnalysis>(API, {}));
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="analysis">
      <div className="analysis-head">
        <h2>{r.analysisTitle}</h2>
        <button
          type="button"
          className="ghost with-icon"
          disabled={busy || data === null}
          onClick={() => void ask()}
        >
          <Sparkles size={16} aria-hidden="true" />
          {busy ? r.analysisBusy : data?.text ? r.analysisAgain : r.analysisAsk}
        </button>
      </div>
      <p className="muted">{r.analysisHint}</p>
      {!data && <Reading error={error} onRetry={retry} />}
      {data && error && <ErrorLine text={error} />}
      {data && !data.text && !busy && <p className="muted">{r.analysisNone}</p>}
      {data?.text && (
        <>
          <p className="analysis-text">{data.text}</p>
          {data.made_at && (
            <small className="muted">
              {r.analysisMade(data.made_by, formatStamp(data.made_at))}
            </small>
          )}
        </>
      )}
    </section>
  );
}
