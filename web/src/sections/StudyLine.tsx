import { formatCount } from "../format";
import { t } from "../strings";
import type { AgentStudy } from "../types";

// Ход изучения чатов номера агентом (D-063): полоса во время работы, итог после.
export default function StudyLine({ study }: { study: AgentStudy | undefined }) {
  if (!study || !study.state) return null;
  const total = formatCount(study.total);
  if (study.state === "done")
    return <p className="muted num">{t.learning.studied(total, formatCount(study.examples))}</p>;
  return (
    <div className="history-bar">
      <p className="muted num">{t.learning.studying(formatCount(study.done), total)}</p>
      <progress
        max={Math.max(study.total, 1)}
        value={study.done}
        aria-label={t.learning.progressLabel}
      />
    </div>
  );
}
