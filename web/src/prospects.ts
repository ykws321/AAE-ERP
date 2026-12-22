// Правила раздела «Поиск компаний» (S78) без интерфейса.
import { t } from "./strings";

// Пустой список компаний: поиск и фильтр ничего не нашли или файла 2ГИС ещё не было.
// «Загрузите файл» видит тот, у кого есть кнопка загрузки.
export function emptyProspects(filtered: boolean, canManage: boolean): string {
  if (filtered) return t.prospects.nothingFound;
  return canManage ? t.prospects.nothing : t.prospects.nothingRead;
}
