import { formatDate } from "./format";
import { errorText, t } from "./strings";
import type { SummaryRecipient } from "./types";

const s = t.summary;

// Строка получателя сводки: учётная запись выключена, отказ номера, последняя сводка или ничего.
export function recipientLine(row: SummaryRecipient): string {
  if (!row.active) return s.inactive;
  if (row.error) return s.fails[row.error] ?? errorText(row.error);
  if (row.sent_on) return s.last(formatDate(row.sent_on), t.chatStatus[row.status] ?? row.status);
  return s.never;
}
