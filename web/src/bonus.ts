import { cleanMoney, cleanNumber, formatMoney, plainNumber } from "./format";
import { t } from "./strings";
import type { BonusGrid, BonusRule } from "./types";

// Сетки бонусов (S59): чистые функции окна «Сетки бонусов». Тексты — в strings.ts.

const b = t.bonus;

// Новое правило вида kind со значениями по умолчанию: правило ничего не платит, пока его не
// заполнят.
export function newRule(kind: BonusRule["kind"]): BonusRule {
  return withKind(
    { name: "", kind, base: "shipped", who: "all", people: [], gate: "0", cap: "0" },
    kind,
  );
}

// Смена вида правила: общие поля остаются, поля вида — по умолчанию.
export function withKind(rule: BonusRule, kind: BonusRule["kind"]): BonusRule {
  const common: BonusRule = {
    name: rule.name,
    kind,
    base: rule.base,
    who: rule.who,
    people: rule.people,
    gate: rule.gate,
    cap: rule.cap,
  };
  if (kind === "percent") return { ...common, scope: "own", rate: "0", rates: {}, threshold: "0" };
  if (kind === "steps")
    return { ...common, unit: "month", value: "percent", steps: ["25", "25", "10"] };
  return { ...common, event: "new_client", amount: "0" };
}

// Число из поля: пустое поле — 0.
export function orZero(value: string | undefined): string {
  return cleanNumber(value) || "0";
}

const sumOrZero = (value: string | undefined) => cleanMoney(value) || "0";

// Ступени из поля «25/25/10»: разделитель — «/» или «;».
export function parseSteps(text: string): string[] {
  return text.split(/[/;]/).map((part) => part.trim());
}

// Правило для сервера: только поля своего вида, числа без пробелов.
export function ruleBody(rule: BonusRule): BonusRule {
  const body: BonusRule = {
    name: rule.name.trim(),
    kind: rule.kind,
    base: rule.base,
    who: rule.who,
    people: rule.who === "people" ? rule.people : [],
    gate: orZero(rule.gate),
    cap: sumOrZero(rule.cap),
  };
  if (rule.kind === "percent") {
    const rates = Object.fromEntries(
      Object.entries(rule.rates ?? {}).map(([person, rate]) => [person, orZero(rate)]),
    );
    return {
      ...body,
      scope: rule.scope,
      rate: orZero(rule.rate),
      rates,
      threshold: sumOrZero(rule.threshold),
    };
  }
  if (rule.kind === "steps") {
    const steps = (rule.steps ?? []).map(rule.value === "amount" ? cleanMoney : cleanNumber);
    return { ...body, unit: rule.unit, value: rule.value, steps: steps.filter(Boolean) };
  }
  return { ...body, event: rule.event, amount: sumOrZero(rule.amount) };
}

// Число сервера «25.00» в поле — «25»: лишние нули мешают читать ставку.
function plain(value: string | undefined): string | undefined {
  return value === undefined ? undefined : String(Number(value));
}

// Правило с сервера для полей окна: числа без лишних нулей.
export function shownRule(rule: BonusRule): BonusRule {
  const shown: BonusRule = { ...rule, gate: plain(rule.gate) ?? "0", cap: plain(rule.cap) ?? "0" };
  for (const key of ["rate", "threshold", "amount"] as const) {
    if (rule[key] !== undefined) shown[key] = plain(rule[key]);
  }
  if (rule.steps) shown.steps = rule.steps.map((step) => String(Number(step)));
  if (rule.rates) {
    shown.rates = Object.fromEntries(
      Object.entries(rule.rates).map(([person, rate]) => [person, String(Number(rate))]),
    );
  }
  return shown;
}

// Месяц «ГГГГ-ММ-ДД» → «ММ.ГГГГ».
export function monthText(day: string): string {
  const [year, month] = day.split("-");
  return `${month}.${year}`;
}

const percent = (value: string | undefined) => `${plainNumber(value ?? "0")}\u00a0%`;
const above = (value: string | undefined) => Number(value) > 0;

// Правило словами для того, кто его только смотрит: 9 серых полей на правило читали как форму, а
// личную ставку — под номером сотрудника (T62, круг 117). names — имена тех, кто назван; у
// менеджера их нет, и сервер отдаёт ему только его ставку.
export function ruleLines(rule: BonusRule, names: Record<string, string>): string[] {
  const lines: string[] = [];
  const own = Object.entries(rule.rates ?? {});
  if (rule.kind === "percent") {
    const base = (rule.scope === "company" ? b.ofCompany : b.ofOwn)[rule.base];
    const mine = own.find(([person]) => !(person in names));
    lines.push(b.percentText(percent(mine ? mine[1] : rule.rate), base));
    if (mine) lines.push(b.mineRate);
    if (above(rule.threshold)) lines.push(b.thresholdText(formatMoney(rule.threshold!)));
    for (const [person, rate] of own)
      if (person in names) lines.push(b.rateText(names[person], percent(rate)));
  } else if (rule.kind === "steps") {
    const step = b.stepText[rule.unit ?? "month"];
    const pay = rule.value === "amount" ? (sum: string) => `${formatMoney(sum)}\u00a0₸` : percent;
    lines.push(b.stepsText((rule.steps ?? []).map((sum, at) => step(at + 1, pay(sum))).join(", ")));
    if (rule.value !== "amount") lines.push(b.stepsBase(b.ofClient[rule.base]));
  } else lines.push(b.fixedText[rule.event ?? "new_client"](formatMoney(rule.amount ?? "0")));
  if (rule.kind !== "percent" && rule.base === "paid") lines.push(b.settled);
  if (above(rule.gate)) lines.push(b.gateText(percent(rule.gate)));
  if (above(rule.cap)) lines.push(b.capText(formatMoney(rule.cap)));
  const people = rule.people.map((person) => names[person]).filter(Boolean);
  if (people.length > 0) lines.push(b.whoText(people.join(", ")));
  return lines;
}

// Что в правиле не примет сервер: поле и границы словами. Раньше отказ «правило заполнено неверно»
// не называл ни правила, ни поля, а правил бывает 20.
export function ruleFault(rule: BonusRule): string {
  const body = ruleBody(rule);
  const number = (text: string | undefined, high: number, digits: number) =>
    new RegExp(`^\\d+(\\.\\d{1,${digits}})?$`).test(text ?? "") && Number(text) <= high;
  const rate = (text: string | undefined) => number(text, 100, 4);
  const sum = (text: string | undefined, high = 999_999_999.99) => number(text, high, 2);
  if (!number(body.gate, 1000, 2)) return b.faults.gate;
  if (!sum(body.cap)) return b.faults.sum(b.cap);
  if (body.kind === "percent") {
    if (![body.rate, ...Object.values(body.rates ?? {})].every(rate)) return b.faults.rate;
    if (!sum(body.threshold, 999_999_999_999.99)) return b.faults.sum(b.threshold);
  } else if (body.kind === "steps") {
    const steps = body.steps ?? [];
    if (steps.length < 1 || steps.length > 12) return b.faults.steps;
    if (!steps.every((step) => (body.value === "amount" ? sum(step) : rate(step))))
      return b.faults.step;
  } else if (!sum(body.amount)) return b.faults.sum(b.amount);
  return body.who === "people" && body.people.length === 0 ? b.faults.people : "";
}

// Первая ошибка сетки: «Правило 2: …».
export function gridFault(rules: BonusRule[]): string {
  const at = rules.findIndex(ruleFault);
  return at < 0 ? "" : `${b.rule(at + 1)}: ${ruleFault(rules[at])}`;
}

// Правило, которое всегда платит 0: ставки, суммы или ступени не заполнены.
export function idleRule(rule: BonusRule): boolean {
  const body = ruleBody(rule);
  if (body.kind === "percent") return ![body.rate, ...Object.values(body.rates ?? {})].some(above);
  return !(body.kind === "steps" ? (body.steps ?? []) : [body.amount]).some(above);
}

// Срок сетки: черновик — без срока; в работе — с месяца; архив — с месяца по месяц. Сетку, которую
// сменили в её первом же месяце, архив показывал сроком «12.2026–11.2026».
export function gridPeriod(grid: BonusGrid): string {
  if (!grid.since) return b.status[grid.status];
  if (!grid.until) return b.sinceText(b.status[grid.status], monthText(grid.since));
  if (grid.until < grid.since) return b.unusedText(monthText(grid.since));
  return b.rangeText(b.status[grid.status], monthText(grid.since), monthText(grid.until));
}

// Месяцы подряд — отрезком: «01.2026–11.2026», а не 11 чисел через запятую.
export function monthSpans(days: string[]): string {
  const index = (day: string) => Number(day.slice(0, 4)) * 12 + Number(day.slice(5, 7));
  const spans: string[][] = [];
  for (const day of days) {
    const last = spans.at(-1);
    if (last && index(day) === index(last[1]) + 1) last[1] = day;
    else spans.push([day, day]);
  }
  return spans
    .map(([from, to]) => (from === to ? monthText(from) : `${monthText(from)}–${monthText(to)}`))
    .join(", ");
}

// Поле type="month" даёт «ГГГГ-ММ»; сервер ждёт 1-е число.
export function firstDay(month: string): string {
  return `${month}-01`;
}
