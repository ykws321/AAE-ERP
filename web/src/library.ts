// База файлов CRM (S30): значок вида файла и строка срока документа.
import { FileBadge, FileText, Image as ImageIcon, ScanLine, Tag } from "lucide-react";
import { formatDate } from "./format";
import { t } from "./strings";
import type { LibraryFile } from "./types";

export const LIBRARY_KINDS = ["photo", "quality", "price", "scan", "other"];

export const KIND_ICONS: Record<string, typeof FileText> = {
  photo: ImageIcon,
  quality: FileBadge,
  price: Tag,
  scan: ScanLine,
  other: FileText,
};

// Срок документа: «действует до» или «срок истёк». Срока нет — пустая строка.
export function validLine(file: Pick<LibraryFile, "valid_until" | "expired">): string {
  if (!file.valid_until) return "";
  const day = formatDate(file.valid_until);
  return file.expired ? t.library.expired(day) : t.library.until(day);
}
