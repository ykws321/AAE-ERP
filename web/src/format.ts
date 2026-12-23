// Вид чисел, дат и телефонов на экране. Функции не меняют данные.

// Разделитель полей строки. Пробел перед точкой неразрывный: точка не начинает новую строку.
export const DOT = "\u00a0· ";

// «+77011234567» → «+7 701 123 45 67». Другой номер остаётся как есть.
export function formatPhone(phone: string): string {
  const match = /^\+7(\d{3})(\d{3})(\d{2})(\d{2})$/.exec(phone);
  return match ? `+7 ${match[1]} ${match[2]} ${match[3]} ${match[4]}` : phone;
}

// Число, которое набрал человек: «1 250,5» → «1250.5». Пробелы, в том числе неразрывные из 1С и
// Excel, — прочь, запятая — точка. Правило 1 на все поля: в «Образцах» «0,5» не принималось, а
// «+» у количества «1 000» в заказе ставил 1 (T62).
export function cleanNumber(text: string | undefined): string {
  return (text ?? "").replace(/\s/g, "").replace(",", ".");
}

// «2024-06-10» → «10.06.2024». Момент ISO — день по часам устройства, не по UTC.
// Плохая дата даёт пустую строку.
export function formatDate(day: string | null): string {
  if (day?.includes("T")) return formatStamp(day).split("\u00a0")[0];
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(day ?? "");
  return match ? `${match[3]}.${match[2]}.${match[1]}` : "";
}

// Момент ISO → «30.11.2026 18:45» по часам устройства: журнал хранит записи годами.
export function formatStamp(moment: string | null): string {
  const date = new Date(moment ?? "");
  if (!moment || Number.isNaN(date.getTime())) return "";
  return formatMoment(moment).replace("\u00a0", `.${date.getFullYear()}\u00a0`);
}

// Момент ISO → «30.11 18:45» по часам устройства. Плохой момент даёт пустую строку.
// Между датой и временем неразрывный пробел: в узкой карточке время не уходит на строку ниже.
export function formatMoment(moment: string | null): string {
  const date = new Date(moment ?? "");
  if (!moment || Number.isNaN(date.getTime())) return "";
  const two = (value: number) => String(value).padStart(2, "0");
  return `${two(date.getDate())}.${two(date.getMonth() + 1)}\u00a0${two(date.getHours())}:${two(date.getMinutes())}`;
}

// «Принята: 22.12 16:36»: дата стоит на 1 строке со своей подписью. Нет момента — пустая строка.
export function momentFact(label: string, moment: string | null): string {
  const text = formatMoment(moment);
  return text && `${label}:\u00a0${text}`;
}

// Момент для поля «дата и время»: «2026-12-01T10:00» по часам устройства.
export function toLocalInput(date: Date): string {
  const two = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}T${two(date.getHours())}:${two(date.getMinutes())}`;
}

// Срок новой задачи: завтра в это же время. Вечером и ночью — завтра в 10:00: в 3 часа ночи задачу не делают.
export function nextDue(now: Date): Date {
  const due = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 10, 0);
  if (now.getHours() >= 9 && now.getHours() < 18) due.setHours(now.getHours(), now.getMinutes());
  return due;
}

// «3100.00» → «3 100», «3500.50» → «3 500,50». Разделитель групп — неразрывный пробел.
export function formatMoney(value: string): string {
  const [whole, cents = ""] = value.split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  return /^0*$/.test(cents) ? grouped : `${grouped},${cents.padEnd(2, "0").slice(0, 2)}`;
}

// Введённая сумма с группами разрядов: «5000000» → «5 000 000». Недописанный или чужой текст
// остаётся как есть.
export function groupSum(text: string): string {
  const match = /^(\d+)([.,]\d*)?$/.exec(text.replace(/\s/g, ""));
  return match ? formatMoney(match[1]) + (match[2] ?? "").replace(".", ",") : text;
}

// Целое число с группами разрядов: 12500 → «12 500».
export function formatCount(value: number): string {
  return formatMoney(String(Math.round(value)));
}

// «25.000» и «кг» → «25 кг». «0.500» → «0,5».
export function formatPack(size: string | null, unit: string): string {
  if (!size) return "";
  const text = size.includes(".") ? size.replace(/0+$/, "").replace(/\.$/, "") : size;
  return `${text.replace(".", ",")} ${unit}`;
}

// Колонка файла → поле клиента. Сервер ждёт обратный вид: поле → колонка.
export function toMapping(fields: string[], choice: Record<number, string>) {
  const mapping: Record<string, number | null> = {};
  for (const field of fields) mapping[field] = null;
  for (const [index, field] of Object.entries(choice)) {
    if (field) mapping[field] = Number(index);
  }
  return mapping;
}

export function fromMapping(mapping: Record<string, number | null>): Record<number, string> {
  const choice: Record<number, string> = {};
  for (const [field, index] of Object.entries(mapping)) {
    if (index !== null) choice[index] = field;
  }
  return choice;
}

// Время для часов отправки: шаг 30 минут, 24 часа. Час номера вне шага остаётся в списке.
export function clockOptions(current: string): string[] {
  const two = (value: number) => String(value).padStart(2, "0");
  const grid = Array.from(
    { length: 48 },
    (_, half) => `${two(half >> 1)}:${half % 2 ? "30" : "00"}`,
  );
  return grid.includes(current) ? grid : [...grid, current].sort();
}

// «ноябрь 2026 г.» из «2026-11-01».
export function monthName(month: string): string {
  const [year, number] = month.split("-").map(Number);
  return new Date(year, number - 1, 1).toLocaleDateString("ru-RU", {
    month: "long",
    year: "numeric",
  });
}

// Дробное число по-русски: 2.456 и 1 знак → «2,5», 12 → «12». Нет числа — «—».
export function formatDecimal(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const fixed = Math.abs(value).toFixed(digits);
  const [whole, part = ""] = (digits > 0 ? fixed.replace(/\.?0+$/, "") : fixed).split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  const sign = value < 0 && Number(fixed) !== 0 ? "-" : "";
  return `${sign}${grouped}${part ? `,${part}` : ""}`;
}

// Секунды между 2 моментами ISO. Нет конца — null.
export function secondsBetween(start: string, end: string | null): number | null {
  if (!end) return null;
  const span = (new Date(end).getTime() - new Date(start).getTime()) / 1000;
  return Number.isNaN(span) ? null : Math.max(0, span);
}
