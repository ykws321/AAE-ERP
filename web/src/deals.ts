// Общие вещи экранов сделок: справочник воронок и тексты.
import { useEffect, useState } from "react";
import { getJson } from "./api";
import { t } from "./strings";
import type { DealsMeta, TaskItem } from "./types";

let cache: Promise<DealsMeta> | null = null;

// Воронки, причины, источники и сотрудники. Сервер отдаёт их 1 раз за открытие приложения.
export function useDealsMeta(): DealsMeta | null {
  const [meta, setMeta] = useState<DealsMeta | null>(null);
  useEffect(() => {
    let active = true;
    cache ??= getJson<DealsMeta>("/api/v1/deals/meta");
    cache
      .then((data) => {
        if (active) setMeta(data);
      })
      .catch(() => {
        cache = null;
      });
    return () => {
      active = false;
    };
  }, []);
  return meta;
}

export function stageName(funnel: string, stage: string): string {
  return t.dealStages[`${funnel}_${stage}`] ?? stage;
}

// Текст задачи: задача человека хранит свой текст, задача этапа — код этапа своей воронки.
export function taskText(task: TaskItem): string {
  return task.title || t.dealTasks[`${task.funnel}_${task.kind}`] || task.kind;
}
