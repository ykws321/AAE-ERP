// Строки карточки «Резервные копии» в консоли платформы (T03, D-068).
import { DOT, formatDate, formatMoment } from "./format";
import { t } from "./strings";
import type { BackupState, RoleDay } from "./types";

// Цвет значка: зелёный — копия цела, красный — копия не сделана или служба стоит.
export function backupBadge(state: BackupState): string {
  if (state.state === "ok") return "state-working";
  if (state.state === "failed" || state.state === "stale") return "state-failed";
  return "";
}

// Строка под заголовком «Последняя целая копия»: время, размер, число копий.
export function backupLine(state: BackupState): string {
  if (state.state === "off") return t.console.backupOff;
  if (!state.last_ok_at) return t.console.backupNone;
  return [
    formatMoment(state.last_ok_at),
    t.chat.size(state.size),
    t.console.backupCopies(state.copies, formatDate(state.oldest_on ?? null)),
  ].join(DOT);
}

// Предупреждение: копия не сделана или новой копии нет дольше 26 часов. Иначе пустая строка.
export function backupProblem(state: BackupState): string {
  if (state.state === "failed") {
    return t.console.backupFailed(
      formatMoment(state.finished_at),
      t.backupErrors[state.error] ?? t.backupErrors.unknown,
    );
  }
  if (state.state === "stale") return t.console.backupStale;
  return "";
}

// Строка «Моего дня» владельца (D-246): консоль открывают редко, а диск кончается без звука.
export function troubleText(trouble: NonNullable<RoleDay["troubles"]>[number]): string {
  if (trouble.kind === "disk") return t.roleDay.diskLow(t.chat.size(trouble.free ?? 0));
  if (trouble.kind === "jobs") return t.roleDay.jobsSilent(formatMoment(trouble.at));
  if (trouble.kind === "certificate") return t.roleDay.certificateEnds(formatDate(trouble.at));
  if (trouble.kind === "site_leads") return t.roleDay.siteSilent(formatMoment(trouble.at));
  if (trouble.kind === "summary") return t.roleDay.summaryFailed;
  if (trouble.kind === "screens") return t.roleDay.screensFell(formatMoment(trouble.at));
  if (trouble.kind === "stood")
    return t.roleDay.stood(formatMoment(trouble.at), formatMoment(trouble.until ?? null));
  if (trouble.kind === "job_fails") {
    const names = (trouble.jobs ?? []).map((kind) => t.jobKinds[kind] ?? kind);
    return t.roleDay.jobFails(names, formatMoment(trouble.at));
  }
  return trouble.at ? t.roleDay.backupOld(formatMoment(trouble.at)) : t.roleDay.backupNever;
}

// Куда ведёт строка: раздел, представление и имя кнопки. Сертификат чинят не в CRM.
export function troublePlace(kind: string): [section: string, view: string, name: string] | null {
  if (kind === "certificate") return null;
  if (kind === "site_leads") return ["site", "leads", t.menu.site];
  return ["console", kind === "summary" ? "summary" : "health", t.menu.console];
}
