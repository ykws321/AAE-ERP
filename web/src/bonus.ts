import { cleanMoney, cleanNumber } from "./format";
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

// Срок сетки: черновик — без срока; в работе — с месяца; архив — с месяца по месяц.
export function gridPeriod(grid: BonusGrid): string {
  if (!grid.since) return b.status[grid.status];
  if (!grid.until) return b.sinceText(b.status[grid.status], monthText(grid.since));
  return b.rangeText(b.status[grid.status], monthText(grid.since), monthText(grid.until));
}

// Поле type="month" даёт «ГГГГ-ММ»; сервер ждёт 1-е число.
export function firstDay(month: string): string {
  return `${month}-01`;
}
