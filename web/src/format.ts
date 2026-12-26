// Вид чисел, дат и телефонов на экране. Функции не меняют данные.
import { now } from "./clock";

// Разделитель полей строки. Пробел перед точкой неразрывный: точка не начинает новую строку.
export const DOT = "\u00a0· ";

// «+77011234567» → «+7 701 123 45 67». Другой номер остаётся как есть.
export function formatPhone(phone: string): string {
  const match = /^\+7(\d{3})(\d{3})(\d{2})(\d{2})$/.exec(phone);
  return match ? `+7 ${match[1]} ${match[2]} ${match[3]} ${match[4]}` : phone;
}

// Число, которое набрал человек: «1 250,5» → «1250.5». Пробелы, в том числе неразрывные из 1С и
// Excel, — прочь, запятая — точка. Правило 1 на все поля: в «Образцах» «0,5» не принималось, а
// «+» у количества «1 000» в заказе ставил 1 (T62). Сумму вставляют из экрана, чата и Excel вместе
// со знаком: «12 500 ₸», «12 500 тг», «15 %». Знак в конце числа не ошибка.
export function cleanNumber(text: string | undefined): string {
  return bare(text).replace(",", ".");
}

const bare = (text: string | undefined) =>
  (text ?? "").replace(/\s/g, "").replace(/^(\d.*?)(?:₸|тг\.?|тенге|kzt|%)$/i, "$1");

// Сумма: после точки у неё не больше 2 цифр. 3 цифры — это разряды: «500.000 тг» — 500 тысяч, а
// лимит клиента и цена на сайте записывали 500 ₸ (T62, круг 110). У количества точка — дробь:
// «1.500» кг — полтора, для него cleanNumber.
export function cleanMoney(text: string | undefined): string {
  const sum = /^([1-9]\d{0,2}(?:([.,])\d{3})(?:\2\d{3})*)((?!\2)[.,]\d{1,2})?$/.exec(bare(text));
  return sum ? sum[1].replaceAll(sum[2], "") + (sum[3] ?? "").replace(",", ".") : cleanNumber(text);
}

// Часы CRM — часы компании: Казахстан, UTC+5 без перевода. Часы устройства не годятся: старый
// Windows считает Алматы за UTC+6, и всё время на экране уходило на час вперёд (T62, D-216).
// Часы и день компании лежат в полях UTC этой даты.
const COMPANY_MS = 5 * 3_600_000;
const companyClock = (moment: Date) => new Date(moment.getTime() + COMPANY_MS);

// Сегодня в компании: YYYY-MM-DD.
export function today(moment: Date = now()): string {
  return companyClock(moment).toISOString().slice(0, 10);
}

// Границы даты, которую вводит человек; те же держит сервер (config/clock.py). С ними браузер
// берёт в год 4 цифры, а не 6.
export const DAY_FIRST = "2000-01-01";
export const DAY_LAST = "2099-12-31";

// Дата набрана целиком. По пути к «2026» поле отдаёт годы 0002, 0020 и 0202 (T62, круг 111).
export const wholeDay = (day: string): boolean =>
  day.length === 10 && day >= DAY_FIRST && day <= DAY_LAST;

// День YYYY-MM-DD через days дней от day.
export function shiftDay(day: string, days: number): string {
  const [year, month, date] = day.split("-").map(Number);
  const moved = new Date(Date.UTC(year, month - 1, date + days));
  return moved.toISOString().slice(0, 10);
}

// «2024-06-10» → «10.06.2024». Момент ISO — день компании, не по UTC.
// Плохая дата даёт пустую строку.
export function formatDate(day: string | null): string {
  if (day?.includes("T")) return formatStamp(day).split("\u00a0")[0];
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(day ?? "");
  return match ? `${match[3]}.${match[2]}.${match[1]}` : "";
}

// Момент ISO → «30.11.2026 18:45»: журнал хранит записи годами. Плохой момент даёт пустую строку.
// Между датой и временем неразрывный пробел: в узкой карточке время не уходит на строку ниже.
export function formatStamp(moment: string | null): string {
  const date = new Date(moment ?? "");
  if (!moment || Number.isNaN(date.getTime())) return "";
  const [day, time] = toLocalInput(date).split("T");
  return `${day.slice(8)}.${day.slice(5, 7)}.${day.slice(0, 4)}\u00a0${time}`;
}

// Момент ISO → «30.11 18:45», а не этого года — «30.11.2024 18:45». CRM хранит заказы и переписку
// годами: заказ за январь 2024 года выглядел как январский заказ этого года (T62, круг 66).
export function formatMoment(moment: string | null, at: Date = now()): string {
  const stamp = formatStamp(moment);
  const year = `.${today(at).slice(0, 4)}\u00a0`;
  return stamp.replace(year, "\u00a0");
}

// Момент для узкого списка: «22.12 16:36», а не этого года — «22.12.2026» без времени, той же
// ширины. С годом и временем в списке диалогов номер клиента терял конец (T62, круг 66).
export function formatShort(moment: string | null, at?: Date): string {
  const [day, time] = formatMoment(moment, at).split("\u00a0");
  return day.length > 5 || !time ? day : `${day}\u00a0${time}`;
}

// «Принята: 22.12 16:36»: дата стоит на 1 строке со своей подписью. Нет момента — пустая строка.
export function momentFact(label: string, moment: string | null, at?: Date): string {
  const text = formatMoment(moment, at);
  return text && `${label}:\u00a0${text}`;
}

// Момент для поля «дата и время»: «2026-12-01T10:00» по часам компании.
export function toLocalInput(date: Date): string {
  return companyClock(date).toISOString().slice(0, 16);
}

// Обратно: что набрано в поле «дата и время» → момент ISO для сервера.
export function fromLocalInput(text: string): string {
  return new Date(Date.parse(`${text}Z`) - COMPANY_MS).toISOString();
}

// Срок новой задачи: завтра в это же время. Вечером и ночью — завтра в 10:00: в 3 часа ночи задачу не делают.
export function nextDue(moment: Date): Date {
  const clock = companyClock(moment);
  const late = clock.getUTCHours() < 9 || clock.getUTCHours() >= 18;
  if (late) clock.setUTCHours(10, 0);
  clock.setUTCDate(clock.getUTCDate() + 1);
  return new Date(clock.getTime() - COMPANY_MS);
}

// «3100.00» → «3 100», «3500.50» → «3 500,50». Разделитель групп — неразрывный пробел.
// Минус — знак «−», а не дефис: по дефису браузер рвёт строку, и сумма теряет знак (T62, круг 72).
export function formatMoney(value: string): string {
  const [whole, cents = ""] = value.replace(/^-/, "−").split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  return /^0*$/.test(cents) ? grouped : `${grouped},${cents.padEnd(2, "0").slice(0, 2)}`;
}

// Введённая сумма с группами разрядов: «5000000» → «5 000 000». Недописанный или чужой текст
// остаётся как есть.
export function groupSum(text: string): string {
  const match = /^(\d+)(\.\d*)?$/.exec(cleanMoney(text));
  return match ? formatMoney(match[1]) + (match[2] ?? "").replace(".", ",") : text;
}

// Целое число с группами разрядов: 12500 → «12 500».
export function formatCount(value: number): string {
  return formatMoney(String(Math.round(value)));
}

// Количество 1С: «2.000» → «2», «1250.500» → «1 250,5». group = false — число для поля ввода.
export function plainNumber(value: string, group = true): string {
  const text = value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
  const [whole, part] = text.split(".");
  const shown = group ? formatMoney(whole) : whole;
  return part ? `${shown},${part}` : shown;
}

// Номер документа 1С — как на бумаге: «4772», а не «00000004772». Клиент называет короткий.
export function onecNumber(number: string): string {
  return number.replace(/^0+(?=\d)/, "");
}

// Число и единица стоят на 1 строке: между ними неразрывный пробел. Без единицы — только число.
export function withUnit(quantity: string, unit: string): string {
  return unit ? `${quantity}\u00a0${unit}` : quantity;
}

// Количество с единицей. 1 вид на всех экранах: «1500 кг» в карточке клиента и «1 500 кг» в
// заказе читались как разные числа (T62, круг 86).
export function formatQty(value: string, unit = ""): string {
  return withUnit(plainNumber(value), unit);
}

// Фасовка: «25.000» и «кг» → «25 кг». Нет веса — пусто.
export function formatPack(size: string | null, unit: string): string {
  return size ? formatQty(size, unit) : "";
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

// «Ноябрь» — подпись строки, где год ясен из окна.
export function monthWord(month: string): string {
  const word = monthName(month).split(" ")[0];
  return word[0].toUpperCase() + word.slice(1);
}

// Дробное число по-русски: 2.456 и 1 знак → «2,5», 12 → «12». Нет числа — «—».
export function formatDecimal(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const fixed = Math.abs(value).toFixed(digits);
  const [whole, part = ""] = (digits > 0 ? fixed.replace(/\.?0+$/, "") : fixed).split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  const sign = value < 0 && Number(fixed) !== 0 ? "−" : "";
  return `${sign}${grouped}${part ? `,${part}` : ""}`;
}

// Секунды между 2 моментами ISO. Нет конца — null.
export function secondsBetween(start: string, end: string | null): number | null {
  if (!end) return null;
  const span = (new Date(end).getTime() - new Date(start).getTime()) / 1000;
  return Number.isNaN(span) ? null : Math.max(0, span);
}

// Сравнение при наборе: без регистра и казахских букв, которых нет на русской раскладке (D-222).
// То же правило держит сервер: backend/config/text.py, fold.
const KAZAKH = "әғқңөұүһіёi";
const RUSSIAN = "агкноуухиеи";
export const fold = (text: string) =>
  text.toLowerCase().replace(/[әғқңөұүһіёi]/g, (letter) => RUSSIAN[KAZAKH.indexOf(letter)]);

// Набрали не в той раскладке: «vfrf» — это «мака», «ЫФМФЕ» — «savat» (D-356). Вышло меньше 4 букв
// или буквы обоих видов — пустая строка: «gel» нашёл бы «пуд». То же правило держит сервер:
// backend/config/text.py, other_layout.
const LATIN = "qwertyuiop[]asdfghjkl;'zxcvbnm,.`";
const CYRILLIC = "йцукенгшщзхъфывапролджэячсмитьбюё";
const SHIFTED: Record<string, string> = {
  ...{ "{": "[", "}": "]", ":": ";", '"': "'", "<": ",", ">": ".", "~": "`" },
};
export function otherLayout(text: string): string {
  const typed = text.toLowerCase();
  const latin = /[a-z]/.test(typed);
  if (latin === /[а-яё]/.test(typed)) return "";
  const [from, to] = latin ? [LATIN, CYRILLIC] : [CYRILLIC, LATIN];
  const other = [...typed]
    .map((key) => (latin ? (SHIFTED[key] ?? key) : key))
    .map((key) => to[from.indexOf(key)] ?? key)
    .join("");
  return (other.match(/[a-zа-яё]/g) ?? []).length >= 4 ? other : "";
}

// Поиск на экране: в value есть каждое слово запроса, в любом порядке. Пустой запрос подходит всем.
export function says(value: string, text: string): boolean {
  const own = fold(value);
  const has = (query: string) =>
    fold(query)
      .split(/\s+/)
      .filter(Boolean)
      .every((word) => own.includes(word));
  const other = otherLayout(text);
  return has(text) || (other !== "" && has(other));
}

// Имя и фамилия сотрудника. Имени нет — пустая строка.
export const fullName = (who: { first_name: string; last_name: string }) =>
  [who.first_name, who.last_name].filter(Boolean).join(" ");

// Название в тексте стоит в кавычках. В названии уже есть свои — вторая пара не нужна:
// «ТОО «Кафе Арай»» читали с 2 закрывающими кавычками подряд (T62, круг 70).
export const quoted = (name: string) => (/[«»"„“”]/.test(name) ? name : `«${name}»`);
