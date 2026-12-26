import { useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import { cleanNumber } from "../format";
import { splitTerm, stageName, termText } from "../deals";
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

// «1,5» дня — 2160 минут. Пустое поле — без срока.
function join(value: string, unit: string): number | null {
  const size = UNITS.find(([code]) => code === unit)?.[1] ?? 1;
  const minutes = Math.round(Number(cleanNumber(value) || NaN) * size);
  return Number.isFinite(minutes) ? minutes : null;
}

// В поле срока — цифры и 1 запятая. Раньше запятая пропадала, и «1,5» становилось «15» (T62).
const onlyTerm = (text: string) => text.replace(/[^\d.,]/g, "").replace(/([.,]\d*)[.,]/g, "$1");

// Дробь пишем с запятой, как во всей CRM: «1,5». Сервер получает точку.
const shown = (value: number | string) => String(value).replace(".", ",");

const rhythmOf = (data: Settings): Record<string, string> =>
  Object.fromEntries(Object.entries(data.rhythm).map(([key, value]) => [key, shown(value)]));

function rhythmHint(data: Settings, key: string): string {
  const [usual, limit] = [shown(data.rhythm_default[key]), data.limits?.[key]];
  return limit ? s.defaultRange(usual, shown(limit[0]), shown(limit[1])) : s.defaultValue(usual);
}

type Row = { funnel: string; stage: string; default: number | null; value: string; unit: string };

// Этап вместе с воронкой: «Предложение» и «Квалификация» есть в нескольких.
const placeOf = (row: { funnel: string; stage: string }): [string, string] => [
  t.dealFunnels[row.funnel] ?? row.funnel,
  stageName(row.funnel, row.stage),
];

const STAGE_MAX = 90 * 1440; // предел сервера: deals.MAX_STAGE_MINUTES

// Что не так и в каком поле. «Проверьте поле» не помогало: полей в окне больше 30 (T62).
function fault(rows: Row[], rhythm: Record<string, string>, limits: Settings["limits"]): string {
  for (const row of rows) {
    const minutes = join(row.value, row.unit);
    const bad = minutes === null ? row.value !== "" : minutes < 1 || minutes > STAGE_MAX;
    if (bad) return s.badStage(...placeOf(row));
  }
  for (const [key, [low, high]] of Object.entries(limits ?? {})) {
    const value = Number(cleanNumber(rhythm[key]) || NaN);
    const whole = key === "factor" ? Number((value * 10).toFixed(6)) : value;
    if (!Number.isInteger(whole) || value < low || value > high)
      return s.badRhythm(t.rhythmFields[key] ?? key, shown(low), shown(high));
  }
  if (Number(rhythm.min_days) > Number(rhythm.max_days))
    return s.badOrder(t.rhythmFields.min_days, t.rhythmFields.max_days);
  // «Потерян» раньше порога риска: CRM не позвала бы вернуть клиента (T62, круг 121).
  for (const key of ["max_days", "new_days"])
    if (Number(rhythm.lost_days) <= Number(rhythm[key]))
      return s.badLost(t.rhythmFields.lost_days, t.rhythmFields[key]);
  return "";
}

// Кто настройки не меняет, читает текст: серые поля обещали бы правку. «По умолчанию» стоит рядом,
// только когда число другое (T62, круг 129).
function ReadRow({ name, value, usual }: { name: string; value: string; usual: string }) {
  return (
    <div className="settings-row read">
      <span>
        {name}
        {value !== usual && <small>{s.defaultValue(usual)}</small>}
      </span>
      <b className="num">{value}</b>
    </div>
  );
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
    setRows(next.stages.map((row) => ({ ...row, ...splitTerm(row.minutes) })));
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
      const was = data.stages.map(({ minutes }) => {
        const { value, unit } = splitTerm(minutes);
        return join(value, unit);
      });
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
      {(edit || !data) && <p className="muted">{s.hint}</p>}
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
                  row.funnel !== funnel ? null : !edit ? (
                    <ReadRow
                      key={`${row.funnel}-${row.stage}`}
                      name={stageName(row.funnel, row.stage)}
                      value={termText(data.stages[index].minutes)}
                      usual={termText(row.default)}
                    />
                  ) : (
                    <label className="settings-row" key={`${row.funnel}-${row.stage}`}>
                      <span>
                        {stageName(row.funnel, row.stage)}
                        <small>{s.defaultValue(termText(row.default))}</small>
                      </span>
                      <input
                        className="num"
                        inputMode="decimal"
                        placeholder={s.noDeadline}
                        aria-label={s.termOf(...placeOf(row))}
                        value={row.value}
                        onChange={(event) =>
                          setRows(
                            rows.map((item, at) =>
                              at === index
                                ? { ...item, value: onlyTerm(event.target.value) }
                                : item,
                            ),
                          )
                        }
                      />
                      <select
                        aria-label={s.unitOf(...placeOf(row))}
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
            {Object.keys(rhythm).map((key) =>
              !edit ? (
                <ReadRow
                  key={key}
                  name={t.rhythmFields[key] ?? key}
                  value={rhythm[key]}
                  usual={shown(data.rhythm_default[key])}
                />
              ) : (
                <label className="settings-row rhythm-row" key={key}>
                  <span>
                    {t.rhythmFields[key] ?? key}
                    <small>{rhythmHint(data, key)}</small>
                  </span>
                  <input
                    className="num"
                    inputMode="decimal"
                    value={rhythm[key]}
                    onChange={(event) => setRhythm({ ...rhythm, [key]: event.target.value })}
                  />
                </label>
              ),
            )}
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
