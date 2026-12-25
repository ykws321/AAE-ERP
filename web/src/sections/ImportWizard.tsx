import { useEffect, useRef, useState } from "react";
import { FileSpreadsheet } from "lucide-react";
import { getJson, postJson, upload } from "../api";
import { DOT, formatCount, formatPhone, fromMapping, toMapping } from "../format";
import { t } from "../strings";
import type { ImportData } from "../types";
import { problemText } from "../hooks";
import { useStep } from "../place";
import { FaultLine, Modal } from "../ui";
import type { Fault } from "../ui";

const IMPORTS = "/api/v1/clients/imports";
const STAT_KEYS = ["rows", "new", "merge_existing", "merge_file", "phones", "skip"] as const;
const RESULT_KEYS = ["created", "updated", "unchanged", "skipped"] as const;

// 3 шага: файл, колонки, проверка. До шага 3 система не меняет базу клиентов.
export default function ImportWizard({
  canCompare,
  onClose,
}: {
  canCompare: boolean;
  onClose: (changed: boolean, compare?: boolean) => void;
}) {
  const [data, setData] = useState<ImportData | null>(null);
  const [step, setStep] = useState(0);
  const [choice, setChoice] = useState<Record<number, string>>({});
  const [fromSheet, setFromSheet] = useState(false);
  const [onlyProblems, setOnlyProblems] = useState(false);
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState<Fault>(null);
  const input = useRef<HTMLInputElement>(null);
  const top = useRef<HTMLOListElement>(null);
  const done = data?.status === "committed";
  const { merged = 0, pairs = 0 } = data?.stats.result ?? {};
  // Загрузка и создаёт клиентов, и дополняет: кнопка считает обоих (T62, круг 77).
  const clients = data ? data.stats.new + data.stats.merge_existing : 0;

  const toColumns = () => {
    if (busy) return false;
    setStep(1);
    return true;
  };
  // «Назад» телефона закрывал всю загрузку, а не возвращал к колонкам (T62, круг 104).
  useStep(step === 2 && !done, toColumns);

  // Новый шаг начинается с начала окна, а не с места кнопки прошлого шага.
  useEffect(() => {
    top.current?.scrollIntoView({ block: "start" });
  }, [step, done]);

  // at — у какой кнопки встанет отказ: у кнопок шага или у галочки «Только с проблемами».
  async function run(work: () => Promise<ImportData>, next: number, at = "step") {
    setBusy(true);
    setFault(null);
    try {
      const fresh = await work();
      setData(fresh);
      setChoice(fromMapping(fresh.mapping));
      setFromSheet(Boolean(fresh.options.city_from_sheet));
      setStep(next);
    } catch (problem) {
      setFault({ at, text: problemText(problem) });
    } finally {
      setBusy(false);
    }
  }

  function pick(index: number, field: string) {
    const next: Record<number, string> = {};
    // 1 поле берётся из 1 колонки: старая колонка этого поля освобождается.
    for (const [key, value] of Object.entries(choice)) {
      if (value !== field) next[Number(key)] = value;
    }
    next[index] = field;
    setChoice(next);
  }

  const showRows = (only: boolean) => {
    if (!data) return;
    setOnlyProblems(only);
    void run(
      () => getJson<ImportData>(`${IMPORTS}/${data.id}`, { only_problems: only }),
      2,
      "rows",
    );
  };

  return (
    <Modal title={t.imports.title} wide sticky onClose={() => onClose(Boolean(done))}>
      <ol className="steps" ref={top} aria-label={t.imports.title}>
        {t.imports.steps.map((title, index) => (
          <li
            key={title}
            aria-current={index === step ? "step" : undefined}
            data-done={index < step || done}
          >
            <span className="num">{index + 1}</span>
            {title}
          </li>
        ))}
      </ol>
      {step === 0 && (
        <div className="drop">
          <FileSpreadsheet aria-hidden="true" />
          <b>{busy ? t.imports.reading : t.imports.drop}</b>
          <p>{t.imports.dropHint}</p>
          <input
            ref={input}
            type="file"
            accept=".xlsx,.csv"
            hidden
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) void run(() => upload<ImportData>(IMPORTS, file), 1);
            }}
          />
          <button
            className="primary compact"
            type="button"
            disabled={busy}
            onClick={() => input.current?.click()}
          >
            {t.imports.choose}
          </button>
          <FaultLine fault={fault} at="step" />
        </div>
      )}

      {step === 1 && data && (
        <>
          <p className="muted">
            {data.file_name}
            {DOT}
            {t.imports.sheets(data.sheets.length)}
            {DOT}
            {t.imports.columnsHint}
          </p>
          <ul className="columns">
            {data.columns.map((column) => (
              <li key={column.index}>
                <div>
                  <b>{column.title || t.imports.noTitle(column.index + 1)}</b>
                  <small>{column.samples.join(DOT)}</small>
                </div>
                <select
                  value={choice[column.index] ?? ""}
                  aria-label={column.title || t.imports.noTitle(column.index + 1)}
                  onChange={(event) => pick(column.index, event.target.value)}
                >
                  <option value="">{t.imports.skipColumn}</option>
                  {data.fields.map((field) => (
                    <option key={field} value={field}>
                      {t.importFields[field] ?? field}
                    </option>
                  ))}
                </select>
              </li>
            ))}
          </ul>
          <label className="check">
            <input
              type="checkbox"
              checked={fromSheet}
              onChange={(event) => setFromSheet(event.target.checked)}
            />
            {t.imports.cityFromSheet}
          </label>
          <FaultLine fault={fault} at="step" />
          <div className="actions">
            <button
              className="primary compact"
              type="button"
              disabled={busy}
              onClick={() =>
                void run(
                  () =>
                    postJson<ImportData>(`${IMPORTS}/${data.id}/mapping`, {
                      mapping: toMapping(data.fields, choice),
                      city_from_sheet: fromSheet,
                    }),
                  2,
                )
              }
            >
              {busy ? t.imports.checking : t.imports.check}
            </button>
          </div>
        </>
      )}

      {step === 2 && data && !done && (
        <>
          <dl className="tiles">
            {STAT_KEYS.map((key) => (
              <div key={key}>
                <dt>{t.imports.stats[key]}</dt>
                <dd className="num">{formatCount(data.stats[key])}</dd>
              </div>
            ))}
          </dl>
          <section className="card-part">
            <h3>{t.imports.problemsTitle}</h3>
            {Object.keys(data.stats.problems).length === 0 ? (
              <p className="muted">{t.imports.noProblems}</p>
            ) : (
              <ul className="problems">
                {Object.entries(data.stats.problems).map(([code, count]) => (
                  <li key={code}>
                    <span className="num">{formatCount(count)}</span>
                    {t.importProblems[code] ?? code}
                  </li>
                ))}
              </ul>
            )}
          </section>
          <label className="check">
            <input
              type="checkbox"
              checked={onlyProblems}
              disabled={busy}
              onChange={(event) => showRows(event.target.checked)}
            />
            {t.imports.onlyProblems}
          </label>
          <FaultLine fault={fault} at="rows" />
          <ul className="preview" aria-busy={busy}>
            {data.rows.map((row) => (
              <li key={row.position}>
                <div>
                  <b>{row.parsed.name}</b>
                  <small>
                    {[
                      t.imports.rowPlace(row.sheet, row.number),
                      row.parsed.city,
                      row.parsed.contact,
                      row.parsed.manager && t.imports.rowManager(row.parsed.manager),
                    ]
                      .filter(Boolean)
                      .join(DOT)}
                  </small>
                  <small className="num">
                    {row.parsed.phones.map((phone) => formatPhone(phone.number)).join(", ")}
                  </small>
                </div>
                <div className="marks">
                  <span className={`badge action-${row.action}`}>
                    {t.importActions[row.action]}
                    {row.action !== "new" && row.parsed.target_text
                      ? `: ${row.parsed.target_text}`
                      : ""}
                  </span>
                  {/* Название другое, а клиент тот же: чем они совпали, решает доверие к загрузке. */}
                  {row.matched_by && <small>{t.importMatches[row.matched_by]}</small>}
                  {row.problems
                    .filter((code) => code !== "empty")
                    .map((code) => (
                      <small key={code}>{t.importProblems[code] ?? code}</small>
                    ))}
                </div>
              </li>
            ))}
          </ul>
          <p className="muted num">{t.imports.sample(data.rows.length, data.stats.rows)}</p>
          <FaultLine fault={fault} at="step" />
          <div className="actions">
            <button className="ghost" type="button" disabled={busy} onClick={toColumns}>
              {t.back}
            </button>
            <button
              className="primary compact"
              type="button"
              disabled={busy || clients === 0}
              onClick={() =>
                void run(() => postJson<ImportData>(`${IMPORTS}/${data.id}/commit`), 2)
              }
            >
              {busy ? t.imports.committing : t.imports.commit(clients)}
            </button>
          </div>
        </>
      )}

      {done && data.stats.result && (
        <>
          <h3 className="done-title">{t.imports.doneTitle}</h3>
          <dl className="tiles">
            {RESULT_KEYS.map((key) => (
              <div key={key}>
                <dt>{t.imports.done[key]}</dt>
                <dd className="num">{formatCount(data.stats.result?.[key] ?? 0)}</dd>
              </div>
            ))}
          </dl>
          {merged > 0 && <p className="muted">{t.imports.merged(merged)}</p>}
          {pairs > 0 && canCompare && <p className="muted">{t.imports.pairs(pairs)}</p>}
          <div className="actions">
            {pairs > 0 && canCompare && (
              <button className="ghost" type="button" onClick={() => onClose(true, true)}>
                {t.imports.comparePairs}
              </button>
            )}
            <button className="primary compact" type="button" onClick={() => onClose(true)}>
              {t.imports.finish}
            </button>
          </div>
        </>
      )}
    </Modal>
  );
}
