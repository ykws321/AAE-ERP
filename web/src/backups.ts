// Строки карточки «Резервные копии» в консоли платформы (T03, D-068).
import { DOT, formatMoment } from "./format";
import { t } from "./strings";
import type { BackupState } from "./types";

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
    t.console.backupCopies(state.copies, state.keep),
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
