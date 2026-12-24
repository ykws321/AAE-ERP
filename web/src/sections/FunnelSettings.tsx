import { useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { cleanNumber } from "../format";
import { stageName } from "../deals";
import { problemText, useAgain } from "../hooks";
import { t } from "../strings";
import { onlyChanged, windowSaved } from "../typed";
import type { FunnelSettings as Settings } from "../types";
import { ErrorLine, Modal, NoteLine, Reading } from "../ui";

const API = "/api/v1/deals/settings";
const s = t.funnelSettings;
const UNITS: [string, number][] = [
  ["minutes", 1],
  ["hours", 60],
  ["days", 1440],
];

// Срок в минутах → число и единица: 1440 → 1 дн., 90 → 90 мин.
function split(minutes: number | null): { value: string; unit: string } {
  if (minutes === null) return { value: "", unit: "days" };
  if (minutes % 1440 === 0) return { value: String(minutes / 1440), unit: "days" };
  if (minutes % 60 === 0) return { value: String(minutes / 60), unit: "hours" };
  return { value: String(minutes), unit: "minutes" };
}

// «1,5» дня — 2160 минут. Пустое поле — без срока.
function join(value: string, unit: string): number | null {
  const size = UNITS.find(([code]) => code === unit)?.[1] ?? 1;
  const minutes = Math.round(Number(cleanNumber(value) || NaN) * size);
  return Number.isFinite(minutes) ? minutes : null;
}

// В поле срока — цифры и 1 запятая. Раньше запятая пропадала, и «1,5» становилось «15» (T62).
const termText = (text: string) => text.replace(/[^\d.,]/g, "").replace(/([.,]\d*)[.,]/g, "$1");

function label(minutes: number | null): string {
  if (minutes === null) return s.noDeadline;
  const part = split(minutes);
  return `${part.value} ${s.units[part.unit]}`;
}

// Дробь пишем с запятой, как во всей CRM: «1,5». Сервер получает точку.
const shown = (value: number | string) => String(value).replace(".", ",");

const rhythmOf = (data: Settings): Record<string, string> =>
  Object.fromEntries(Object.entries(data.rhythm).map(([key, value]) => [key, shown(value)]));

function rhythmHint(data: Settings, key: string): string {
  const [usual, limit] = [shown(data.rhythm_default[key]), data.limits?.[key]];
  return limit ? s.defaultRange(usual, shown(limit[0]), shown(limit[1])) : s.defaultValue(usual);
}

type Row = { funnel: string; stage: string; default: number | null; value: string; unit: string };

const STAGE_MAX = 90 * 1440; // предел сервера: deals.MAX_STAGE_MINUTES

// Что не так и в каком поле. «Проверьте поле» не помогало: полей в окне больше 30 (T62).
function fault(rows: Row[], rhythm: Record<string, string>, limits: Settings["limits"]): string {
  for (const row of rows) {
    const minutes = join(row.value, row.unit);
    const bad = minutes === null ? row.value !== "" : minutes < 1 || minutes > STAGE_MAX;
    if (bad) return s.badStage(stageName(row.funnel, row.stage));
  }
  for (const [key, [low, high]] of Object.entries(limits ?? {})) {
    const value = Number(cleanNumber(rhythm[key]) || NaN);
    const whole = key === "factor" ? Number((value * 10).toFixed(6)) : value;
    if (!Number.isInteger(whole) || value < low || value > high)
      return s.badRhythm(t.rhythmFields[key] ?? key, shown(low), shown(high));
  }
  if (Number(rhythm.min_days) > Number(rhythm.max_days))
    return s.badOrder(t.rhythmFields.min_days, t.rhythmFields.max_days);
  return "";
}

// Настройки воронок без программиста: сроки этапов и параметры ритма (S24).
export default function FunnelSettings({ onClose }: { onClose: () => void }) {
  const [data, setData] = useState<Settings | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [rhythm, setRhythm] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [done, setDone] = useState("");

  function show(next: Settings) {
    setData(next);
    setRows(next.stages.map((row) => ({ ...row, ...split(row.minutes) })));
    setRhythm(rhythmOf(next));
  }

  useEffect(() => {
    let active = true;
    getJson<Settings>(API)
      .then((next) => active && show(next))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [again]);

  async function save() {
    if (!data) return;
    const wrong = fault(rows, rhythm, data.limits);
    setError(wrong);
    if (wrong) return setDone("");
    setBusy(true);
    setDone("");
    try {
      // Уходят только изменённые строки: срок, который в это время сменил другой, цел (D-236).
      const was = data.stages.map((row) => join(split(row.minutes).value, split(row.minutes).unit));
      const stages = rows.map((row) => ({
        funnel: row.funnel,
        stage: row.stage,
        minutes: join(row.value, row.unit),
      }));
      const body = {
        stages: stages.filter((row, index) => row.minutes !== was[index]),
        rhythm: Object.fromEntries(
          Object.entries(onlyChanged(rhythm, rhythmOf(data))).map(([key, value]) => [
            key,
            key === "factor" ? cleanNumber(value) : Number.parseInt(cleanNumber(value) || "0", 10),
          ]),
        ),
      };
      show(await postJson<Settings>(API, body));
      windowSaved();
      setDone(Object.keys(body.rhythm).length > 0 ? s.savedRhythm : s.saved);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const edit = data?.can_edit ?? false;
  const funnels = [...new Set(rows.map((row) => row.funnel))];
  return (
    <Modal title={s.title} onClose={onClose} wide sticky>
      <p className="muted">{s.hint}</p>
      {!data && <Reading error={error} onRetry={retry} />}
      {!edit && data && <p className="muted">{s.readOnly}</p>}
      {data && (
        <div className="settings-grid">
          <section className="card-part">
            <h3>{s.stages}</h3>
            {funnels.map((funnel) => (
              <div className="settings-funnel" key={funnel}>
                <h4>{t.dealFunnels[funnel] ?? funnel}</h4>
                {rows.map((row, index) =>
                  row.funnel !== funnel ? null : (
                    <label className="settings-row" key={`${row.funnel}-${row.stage}`}>
                      <span>
                        {stageName(row.funnel, row.stage)}
                        <small>{s.defaultValue(label(row.default))}</small>
                      </span>
                      <input
                        className="num"
                        inputMode="decimal"
                        disabled={!edit}
                        placeholder={s.noDeadline}
                        aria-label={`${s.minutes}: ${stageName(row.funnel, row.stage)}`}
                        value={row.value}
                        onChange={(event) =>
                          setRows(
                            rows.map((item, at) =>
                              at === index
                                ? { ...item, value: termText(event.target.value) }
                                : item,
                            ),
                          )
                        }
                      />
                      <select
                        disabled={!edit}
                        aria-label={s.minutes}
                        value={row.unit}
                        onChange={(event) =>
                          setRows(
                            rows.map((item, at) =>
                              at === index ? { ...item, unit: event.target.value } : item,
                            ),
                          )
                        }
                      >
                        {UNITS.map(([code]) => (
                          <option key={code} value={code}>
                            {s.units[code]}
                          </option>
                        ))}
                      </select>
                    </label>
                  ),
                )}
              </div>
            ))}
          </section>
          <section className="card-part">
            <h3>{s.rhythm}</h3>
            {Object.keys(rhythm).map((key) => (
              <label className="settings-row rhythm-row" key={key}>
                <span>
                  {t.rhythmFields[key] ?? key}
                  <small>{rhythmHint(data, key)}</small>
                </span>
                <input
                  className="num"
                  inputMode="decimal"
                  disabled={!edit}
                  value={rhythm[key]}
                  onChange={(event) => setRhythm({ ...rhythm, [key]: event.target.value })}
                />
              </label>
            ))}
          </section>
        </div>
      )}
      {data && error && <ErrorLine text={error} />}
      <NoteLine note={done ? { ok: true, text: done } : null} />
      {edit && (
        <div className="actions">
          <button className="primary compact" type="button" disabled={busy} onClick={save}>
            {t.save}
          </button>
        </div>
      )}
    </Modal>
  );
}
