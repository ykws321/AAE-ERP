import { describe, expect, it } from "vitest";
import { monthName } from "./format";
import {
  asCards,
  cellText,
  clientOf,
  fileLabels,
  formatMetric,
  formatTile,
  itemLabel,
  nothingIn,
  orderIds,
  PERIODS,
  periodOf,
} from "./reports";
import { t } from "./strings";
import type { ReportPanel } from "./types";

const NBSP = " ";

describe("период отчёта", () => {
  it("считает заготовки от дня сервера", () => {
    expect(periodOf("month", "2026-12-01")).toEqual({ from: "2026-12-01", to: "2026-12-01" });
    expect(periodOf("last_month", "2026-01-15")).toEqual({ from: "2025-12-01", to: "2025-12-31" });
    expect(periodOf("last_month", "2026-03-31")).toEqual({ from: "2026-02-01", to: "2026-02-28" });
    expect(periodOf("days30", "2026-12-01")).toEqual({ from: "2026-11-02", to: "2026-12-01" });
    expect(periodOf("year", "2026-12-01")).toEqual({ from: "2026-01-01", to: "2026-12-01" });
    // В январе смотрят прошлый год: раньше для него вводили 2 даты.
    expect(periodOf("last_year", "2027-01-04")).toEqual({ from: "2026-01-01", to: "2026-12-31" });
    expect(PERIODS).toContain("last_year");
    expect(PERIODS.every((key) => t.reports.periods[key])).toBe(true);
  });
});

describe("таблица на телефоне", () => {
  const of = (...kinds: string[]) => asCards(kinds.map((kind) => ({ kind })));

  it("от 4 колонок или от 2 колонок со словами — карточки", () => {
    expect(of("text", "count", "count", "percent")).toBe(true);
    expect(of("text", "text", "date")).toBe(true);
    expect(of("text", "reason")).toBe(true);
  });

  it("слово и 2 числа входят таблицей", () => {
    expect(of("text", "count", "percent")).toBe(false);
  });
});

describe("число метрики", () => {
  it("пишет деньги, счёт, долю, дни и минуты", () => {
    expect(formatMetric("money", "1700.00")).toBe(`1${NBSP}700${NBSP}₸`);
    expect(formatMetric("count", 12500)).toBe(`12${NBSP}500`);
    expect(formatMetric("percent", "66.7")).toBe(`66,7${NBSP}%`);
    expect(formatMetric("percent", "100.0")).toBe(`100${NBSP}%`);
    expect(formatMetric("percent", "116.22")).toBe(`116,2${NBSP}%`);
    expect(formatMetric("percent", "-37.5")).toBe(`−37,5${NBSP}%`);
    expect(formatMetric("days", "3.0")).toBe("3\u00a0дн.");
    expect(formatMetric("minutes", "12.5")).toBe("12,5\u00a0мин");
  });

  it("пишет часы, дату и состояние обмена", () => {
    expect(formatMetric("hours", "1.5")).toBe("1,5\u00a0ч");
    // «160,3 ч» в уме делили на 24 (круг 98).
    expect(formatMetric("hours", "47.9")).toBe("47,9\u00a0ч");
    expect(formatMetric("hours", "48")).toBe("2\u00a0дн.");
    expect(formatMetric("hours", "160.3")).toBe("6\u00a0дн.");
    expect(formatMetric("date", "2026-05-14")).toBe("14.05.2026");
    expect(formatMetric("state", "late")).toBe("Остановлен");
    expect(formatMetric("state", "unknown")).toBe("unknown");
    // Часы устройства: день и час зависят от пояса, минуты — нет.
    expect(formatMetric("datetime", "2026-11-10T12:05:00Z")).toMatch(
      /^\d\d\.11\.2026\u00a0\d\d:05$/,
    );
  });

  it("плитка показывает деньги без тиынов, таблица — точно", () => {
    expect(formatTile("money", "275416.67")).toBe(`275${NBSP}417${NBSP}₸`);
    expect(formatMetric("money", "275416.67")).toBe(`275${NBSP}416,67${NBSP}₸`);
    expect(formatTile("percent", "6.9")).toBe(`6,9${NBSP}%`);
    expect(formatTile("money", null)).toBe("—");
  });

  it("пустое значение даёт прочерк", () => {
    expect(formatMetric("money", null)).toBe("—");
    expect(formatMetric("percent", undefined)).toBe("—");
  });
});

describe("пустая панель", () => {
  const panel = (part: Partial<ReportPanel>) =>
    ({ tiles: [], bars: [], tables: [], ...part }) as unknown as ReportPanel;
  const tile = (value: unknown) => ({ tiles: [{ key: "leads", kind: "count", value }] as never });
  it("нули, прочерки и слово «Плана нет» — данных нет", () => {
    for (const value of [0, "0", "0.00", null, "none"])
      expect(nothingIn(panel(tile(value)))).toBe(true);
    const zero = { key: "debt", kind: "money", items: [{ key: "a", value: "0", count: 0 }] };
    expect(nothingIn(panel({ bars: [zero] }))).toBe(true);
    expect(nothingIn(panel({ tables: [{ key: "x", columns: [], rows: [], total: 0 }] }))).toBe(
      true,
    );
  });
  it("число в плитке, полосе или строка таблицы — данные есть", () => {
    expect(nothingIn(panel(tile("12.50")))).toBe(false);
    const bar = (item: object) => [{ key: "abc", kind: "money", items: [item] }] as never;
    expect(nothingIn(panel({ bars: bar({ key: "a", value: 5 }) }))).toBe(false);
    expect(nothingIn(panel({ bars: bar({ key: "a", value: 0, count: 2 }) }))).toBe(false);
    expect(nothingIn(panel({ tables: [{ key: "x", columns: [], rows: [{}], total: 1 }] }))).toBe(
      false,
    );
  });
});

describe("подписи панели", () => {
  it("называют коды в ячейках и полосах", () => {
    expect(cellText("group", "text", "")).toBe("Без группы");
    expect(cellText("group", "text", "Мак")).toBe("Мак");
    expect(cellText("field", "text", "bin")).toBe("БИН или ИИН");
    expect(cellText("owner", "text", "")).toBe("Без менеджера");
    // A-033: сверка с 1С — код расхождения, режим документов, суммы 1С нет.
    expect(cellText("issue", "text", "not_posted")).toBe(
      "Накладная не проведена в\u00a01С больше суток",
    );
    expect(cellText("docs_mode", "text", "with")).toBe("С\u00a0документами");
    expect(cellText("onec_sum", "money", null)).toBe("—");
    // T10: оплаты 1С — вид оплаты, как найден заказ, отметка в CRM, пустые ячейки.
    expect(cellText("pay_kind", "text", "cash")).toBe("Касса");
    expect(cellText("match", "text", "amount")).toBe("По клиенту и сумме");
    expect(cellText("match", "text", "")).toBe("Не найден");
    expect(cellText("pay_state", "text", "not_marked")).toBe("Не отмечена");
    expect(cellText("pay_state", "text", "")).toBe("—");
    expect(cellText("orders", "text", "")).toBe("—");
    expect(cellText("orders", "text", "325, 326")).toBe("325, 326");
    expect(cellText("pay_number", "text", "")).toBe("—");
    expect(cellText("pay_day", "date", null)).toBe("—");
    // S58: строка продажи 1С без товара в справочнике и закупка без поставщика.
    expect(cellText("product", "text", "")).toBe("Нет в\u00a0справочнике товаров");
    expect(cellText("product", "text", "Мак")).toBe("Мак");
    expect(cellText("supplier", "text", "")).toBe("—");
    // S60: клиент без индустрии.
    expect(cellText("segment", "text", "")).toBe("Без сегмента");
    expect(cellText("segment", "text", "Пекарни и кофейни")).toBe("Пекарни и кофейни");
    expect(cellText("shipped_sum", "money", "10.00")).toBe(`10${NBSP}₸`);
    expect(itemLabel("groups", "_other")).toBe("Другие группы");
    expect(cellText("cohort", "text", "2026-05")).toBe("05.2026");
    expect(cellText("xyz", "text", "")).toBe("—");
    expect(cellText("xyz", "text", "Y")).toBe("Y");
    // S59: правило без названия — по виду; с названием — как есть; пометка правила.
    expect(cellText("part", "text", "rule_steps")).toBe("Ступени за нового клиента");
    expect(cellText("part", "text", "Доля отгрузок")).toBe("Доля отгрузок");
    expect(cellText("bonus_note", "text", "gate")).toBe("План ниже порога");
    expect(cellText("bonus_note", "text", "")).toBe("");
    expect(formatMetric("plan", "approval")).toBe("Ждёт директора");
    expect(cellText("skill", "text", "price")).toBe("Цена и наличие");
    expect(monthName("2026-11-01")).toMatch(/^ноябрь 2026/);
    // Буква класса стоит со словами (круг 98).
    expect(itemLabel("abc", "A")).toBe("A\u00a0— первые 80\u00a0% суммы");
    expect(itemLabel("xyz", "Z")).toBe("Z\u00a0— покупают от случая к\u00a0случаю");
    expect(itemLabel("abc", "D")).toBe("D");
    expect(itemLabel("debt_ages", "0_30")).toBe("0–30\u00a0дней");
  });

  it("файл получает подписи экрана, только если текст отличается от значения", () => {
    const data: ReportPanel = {
      panel: "products",
      start: "2026-11-01",
      end: "2026-11-30",
      docs: "with",
      tiles: [{ key: "lost_sum", kind: "money", value: "10.00" }],
      bars: [
        {
          key: "groups",
          kind: "money",
          items: [
            { key: "Мак", value: "5" },
            { key: "_other", value: "5" },
          ],
        },
      ],
      tables: [
        {
          key: "groups",
          columns: [
            { key: "group", kind: "text" },
            { key: "share", kind: "percent" },
          ],
          rows: [{ group: "" }, { group: "Мак" }],
          total: 2,
        },
      ],
    };
    expect(fileLabels(data, "Товары", true, "with")).toEqual({
      title: "Товары",
      period: "Период",
      docs: "Режим документов: С документами",
      lost_sum: "Упущенный спрос",
      "bar:groups": "Продажи по группам товара",
      "item:groups:_other": "Другие группы",
      "table:groups": "По группам товара",
      group: "Группа",
      share: "Доля",
      "value:group:": "Без группы",
    });
    expect(
      fileLabels(
        { ...data, tiles: [{ key: "exchange", kind: "state", value: "ok" }] },
        "Качество данных",
        false,
        "",
        "2026-12-25T05:25:00+05:00",
      ),
    ).toMatchObject({
      period: "На дату",
      "sheet:onec":
        "Обмен с 1С стоит с 25.12.2026 05:25. Документы 1С с того времени в отчёт не вошли.",
      "value:exchange:ok": "В порядке",
    });
  });
});

it("Excel получает слова и для строк, которых нет на экране", () => {
  const table = (key: string, rows: object[]) => ({
    key: "purchase",
    columns: [{ key, kind: "text" }],
    rows: rows as Record<string, unknown>[],
    total: 400,
  });
  const labels = (key: string, rows: object[]) =>
    fileLabels({ tiles: [], bars: [], tables: [table(key, rows)] } as never, "Закуп", true, "");
  // На экране 1-е строки «Растёт», «Стоп» стоит дальше предела.
  expect(labels("signal", [{ signal: "up" }])).toMatchObject({
    "value:signal:up": "Растёт",
    "value:signal:stopped": "Стоп",
  });
  expect(labels("group", [{ group: "Мак" }])).toMatchObject({ "value:group:": "Без группы" });
  expect(labels("owner", [])).toMatchObject({ "value:owner:": "Без менеджера" });
  // Число без слова подписи не получает.
  expect(Object.keys(labels("sum_4w", [{ sum_4w: "5" }]))).not.toContain("value:sum_4w:");
});

describe("forecast cells", () => {
  it("shows a quantity without trailing zeros", () => {
    expect(formatMetric("qty", "18.250")).toBe("18,25");
    expect(formatMetric("qty", "20.000")).toBe("20");
    expect(formatMetric("qty", "106")).toBe("106");
    expect(formatMetric("qty", null)).toBe("—");
  });

  it("names the demand signal", () => {
    expect(cellText("signal", "text", "stopped")).toBe("Стоп");
    expect(cellText("signal", "text", "up")).toBe("Растёт");
  });

  it("каждый номер заказа в ячейке — ссылка на свой заказ", () => {
    expect(orderIds("orders", "325, 326")).toEqual([325, 326]);
    expect(orderIds("order", 15)).toEqual([15]);
    // Заказ не найден или в ячейке слова — текст остаётся текстом.
    expect(orderIds("orders", "")).toBeNull();
    expect(orderIds("orders", null)).toBeNull();
    expect(orderIds("orders", "325, счёт")).toBeNull();
    expect(orderIds("shipped_orders", 6)).toBeNull();
  });

  it("имя клиента с номером карточки — ссылка, контрагент 1С без карточки — текст", () => {
    const row = { client: "Проба кафе", client_id: 7, owner: "Алия" };
    expect(clientOf("client", row)).toEqual({ id: 7, name: "Проба кафе" });
    expect(clientOf("client_name", { client_name: "Проба", client_id: 8 })?.id).toBe(8);
    expect(clientOf("client", { client: "ТОО Проба", client_id: null })).toBeNull();
    expect(clientOf("owner", row)).toBeNull();
    expect(clientOf("client", { client: "", client_id: 7 })).toBeNull();
  });
});
