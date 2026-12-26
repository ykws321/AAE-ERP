// Сбой экрана узнаёт и владелец платформы (T92, D-365). Раньше причину видел только сотрудник, у
// которого упал раздел или окно, и ждали его снимка.
import { postJson } from "./api";
import { buildOf } from "./fresh";
import { t } from "./strings";

export const myBuild = (): string => buildOf(document.head.innerHTML);

// 1 сбой вкладка сообщает 1 раз: «Повторить» десять раз — не десять сбоев.
let told = new Set<string>();
export const forgetFaults = () => void (told = new Set());

export function tellFault(place: string, problem: unknown): void {
  const cause = problem instanceof Error ? problem.message : String(problem);
  const key = `${place}|${cause}`;
  if (told.has(key)) return;
  told.add(key);
  // Ответ не нужен: сервер не принял — у человека на экране и так стоит ошибка.
  postJson("/api/v1/account/faults", {
    place: place.slice(0, 200),
    cause: cause.slice(0, 2000),
    build: myBuild().slice(0, 400),
  }).catch(() => undefined);
}

// Окно называет запись, которую держит: заказ, клиент. У окна без записи место — раздел под ним.
export const windowPlace = (kind?: string): string =>
  kind ?? `${/^#\/([a-z_]+)/.exec(window.location.hash)?.[1] ?? "page"}/window`;

// Место словами экрана: «clients/list» — раздел «Клиенты», «order» — окно заказа.
export function faultPlace(place: string): string {
  const [section] = place.split("/");
  return t.fell.places[place] ?? t.menu[section] ?? t.fell.places.page;
}
