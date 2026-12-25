// База файлов CRM (S30): значок вида файла и строка срока документа.
import { FileBadge, FileText, Image as ImageIcon, ScanLine, Tag } from "lucide-react";
import { formatDate } from "./format";
import { t } from "./strings";
import type { LibraryFile } from "./types";

// Виды файлов, которые берёт сервер: channels.check_upload.
export const FILE_TYPES =
  ".pdf,.doc,.docx,.xls,.xlsx,.csv,.txt,.jpg,.jpeg,.png,.webp,.mp4,.mp3,.ogg,.m4a";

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

// Сертификат без товара заказ не видит, а фото без товара не найти (T62, круг 114).
const OF_PRODUCT = ["quality", "photo"];
export const needsProduct = (file: Pick<LibraryFile, "kind" | "products">): boolean =>
  OF_PRODUCT.includes(file.kind) && file.products.length === 0;

// Слова документа и камеры, а не товара: «Сертификат халал глазурь белая», «IMG_1007».
const NOT_PRODUCT =
  /^(?:сертификат|деклараци|удостоверени|протокол|соответстви|качеств|испытани|халал|паспорт|парти|документ|файл|фото|скан|для$|еаэс|img|image|pxl|mvimg|screenshot|снимок|photo|scan|whatsapp|dsc|document|file|copy)/;

// Название файла называет товар: подбор начинается с этих слов, их не печатают заново. Слов 2:
// чем их больше, тем реже товар находится. Товара в названии нет — пустая строка.
export function productWords(title: string): string {
  const words = title.split(/[^\p{L}\d]+/u).filter((word) => {
    return /\p{L}{3}/u.test(word) && !/\d{3}/.test(word) && !NOT_PRODUCT.test(word.toLowerCase());
  });
  return words.slice(0, 2).join(" ");
}
