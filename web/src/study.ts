import { useEffect, useState } from "react";
import { getJson } from "./api";
import type { Me } from "./api";
import type { AgentLearning, AgentStudy } from "./types";

// Пока агент изучает чаты, ход читается заново раз в 5 секунд.
export const STUDY_POLL_MS = 5000;

// Изучение идёт или модель делает выводы: экран читает ход снова.
export function studyBusy(rows: AgentStudy[]): boolean {
  return rows.some((row) => row.state === "run" || row.digest === "wait");
}

// Изучение чатов по номерам для карточек номеров. Нет раздела «Агент» — пустой список.
// Ошибка чтения не мешает карточкам номеров: строка изучения просто не видна. Ошибку
// показывает вкладка «Агент» → «Обучение».
export function useStudies(me: Me, turn: unknown): Record<number, AgentStudy> {
  const allowed = me.menu.includes("agent") && me.actions.includes("agent.review");
  const [rows, setRows] = useState<AgentStudy[]>([]);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!allowed) return;
    let active = true;
    getJson<AgentLearning>("/api/v1/agent/learning")
      .then((data) => active && setRows(data.studies))
      .catch(() => active && setRows([]));
    return () => {
      active = false;
    };
  }, [allowed, turn, tick]);

  const busy = studyBusy(rows);
  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(() => setTick((value) => value + 1), STUDY_POLL_MS);
    return () => window.clearInterval(timer);
  }, [busy]);

  return Object.fromEntries(rows.map((row) => [row.channel_id, row]));
}
