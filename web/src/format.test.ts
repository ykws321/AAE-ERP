import { afterEach, describe, expect, it, test, vi } from "vitest";
import {
  cleanMoney,
  cleanNumber,
  clockOptions,
  fold,
  otherLayout,
  says,
  formatCount,
  formatDecimal,
  formatDate,
  formatMoment,
  momentFact,
  formatMoney,
  formatStamp,
  onecNumber,
  fromLocalInput,
  formatPack,
  formatQty,
  plainNumber,
  formatPhone,
  fromMapping,
  groupSum,
  secondsBetween,
  nextDue,
  quoted,
  shiftDay,
  toLocalInput,
  today,
  toMapping,
} from "./format";
import { t } from "./strings";

describe("formatPhone", () => {
  it("groups a Kazakhstan number", () => {
    expect(formatPhone("+77011234567")).toBe("+7 701 123 45 67");
  });
  it("keeps another number as it is", () => {
    expect(formatPhone("+996555123456")).toBe("+996555123456");
    expect(formatPhone("")).toBe("");
  });
});

describe("formatDate", () => {
  it("shows day, month, year", () => {
    expect(formatDate("2024-06-10")).toBe("10.06.2024");
    // Момент — день компании: 02:30 в Алматы ещё вчера по UTC (T62).
    expect(formatDate("2026-12-01T21:30:00Z")).toBe("02.12.2026");
    expect(formatDate("2026-11-30T15:00:00Z")).toBe("30.11.2026");
  });
  it("gives an empty text for no date", () => {
    expect(formatDate(null)).toBe("");
    expect(formatDate("soon")).toBe("");
  });
});

describe("formatCount", () => {
  it("groups digits and keeps small numbers", () => {
    expect(formatCount(12500)).toBe("12\u00a0500");
    expect(formatCount(1234567)).toBe("1\u00a0234\u00a0567");
    expect(formatCount(60)).toBe("60");
    expect(formatCount(0)).toBe("0");
  });
});

describe("groupSum", () => {
  it("разделяет разряды введённой суммы", () => {
    expect(groupSum("5000000")).toBe(formatMoney("5000000"));
    expect(groupSum("5000000")).toHaveLength(9);
    expect(groupSum("5 000 000")).toBe(formatMoney("5000000"));
    expect(groupSum("1250.5")).toBe(`${formatMoney("1250")},5`);
    expect(groupSum("1250,")).toBe(`${formatMoney("1250")},`);
  });
  it("не трогает пустое поле и текст, который не сумма", () => {
    expect(groupSum("")).toBe("");
    expect(groupSum("12а")).toBe("12а");
    expect(groupSum("1.2.3")).toBe("1.2.3");
  });
});

describe("formatMoney", () => {
  it("groups thousands and hides zero cents", () => {
    expect(formatMoney("3100.00")).toBe("3 100");
    expect(formatMoney("1234567.00")).toBe("1 234 567");
    expect(formatMoney("815")).toBe("815");
  });
  it("keeps real cents", () => {
    expect(formatMoney("3500.50")).toBe("3 500,50");
    expect(formatMoney("0.05")).toBe("0,05");
  });
});

describe("количество", () => {
  it("1 вид на всех экранах: разряды, запятая, без лишних нулей", () => {
    const shown = ["52.000", "0.500", "100", "1250.500", "-1500.000"].map((row) =>
      plainNumber(row),
    );
    expect(shown).toEqual(["52", "0,5", "100", "1\u00a0250,5", "−1\u00a0500"]);
    expect(plainNumber("1250.500", false)).toBe("1250,5"); // поле ввода
    expect(formatQty("1500.000", "кг")).toBe("1\u00a0500\u00a0кг");
    expect(formatQty("3.000")).toBe("3");
  });
});

describe("formatPack", () => {
  it("drops zeros after the point", () => {
    expect(formatPack("25.000", "кг")).toBe("25 кг");
    expect(formatPack("0.500", "л")).toBe("0,5 л");
    expect(formatPack("100", "г")).toBe("100 г");
  });
  it("gives an empty text for no pack", () => {
    expect(formatPack(null, "")).toBe("");
  });
});

describe("mapping", () => {
  const fields = ["name", "phone", "city"];
  it("turns column choices into the server form", () => {
    expect(toMapping(fields, { 1: "name", 3: "phone", 4: "" })).toEqual({
      name: 1,
      phone: 3,
      city: null,
    });
  });
  it("turns the server form into column choices and back", () => {
    const mapping = { name: 1, phone: 3, city: null };
    expect(fromMapping(mapping)).toEqual({ 1: "name", 3: "phone" });
    expect(toMapping(fields, fromMapping(mapping))).toEqual(mapping);
  });
});

describe("momentFact", () => {
  it("держит дату на строке со своей подписью", () => {
    const moment = "2026-12-22T11:36:00Z";
    expect(momentFact("Принята", moment, new Date(moment))).toBe("Принята:\u00a022.12\u00a016:36");
  });

  it("без момента не пишет и подпись", () => {
    expect(momentFact("Выдано", null)).toBe("");
  });
});

describe("formatMoment", () => {
  it("shows day, month and time by the clock of the company", () => {
    const moment = new Date("2026-11-30T18:05+05:00");
    // Неразрывный пробел: в узкой карточке время не отрывается от даты.
    expect(formatMoment(moment.toISOString(), moment)).toBe("30.11\u00a018:05");
  });
  // CRM хранит заказы годами: заказ за январь 2024 года выглядел как январский этого года (круг 66).
  it("shows the year when the moment is not of this year", () => {
    const now = new Date("2026-12-23T12:00:00Z");
    expect(formatMoment("2024-01-07T07:21:22Z", now)).toBe("07.01.2024\u00a012:21");
    expect(formatMoment("2027-01-05T05:00:00Z", now)).toBe("05.01.2027\u00a010:00");
    // Год — год компании: в Алматы 2027 год наступает на 5 часов раньше, чем по UTC.
    const night = new Date("2026-12-31T19:10:00Z");
    expect(formatMoment("2026-12-31T19:10:00Z", night)).toBe("01.01\u00a000:10");
    expect(formatMoment("2026-12-31T18:40:00Z", night)).toBe("31.12.2026\u00a023:40");
    // Без now — часы сейчас.
    expect(formatMoment("2001-02-03T04:05:00Z")).toBe("03.02.2001\u00a009:05");
  });
  it("gives an empty text for a bad moment", () => {
    expect(formatMoment(null)).toBe("");
    expect(formatMoment("завтра")).toBe("");
  });
});

describe("formatStamp", () => {
  it("shows the year: the journal keeps records for years", () => {
    const moment = new Date("2026-11-30T18:05+05:00");
    expect(formatStamp(moment.toISOString())).toBe("30.11.2026\u00a018:05");
  });
  it("gives an empty text for a bad moment", () => {
    expect(formatStamp("завтра")).toBe("");
  });
});

describe("nextDue", () => {
  const at = (hour: number, minute: number) =>
    toLocalInput(nextDue(new Date(Date.UTC(2026, 11, 31, hour - 5, minute))));
  it("offers the same time tomorrow during the working day", () => {
    expect(at(9, 0)).toBe("2027-01-01T09:00");
    expect(at(14, 35)).toBe("2027-01-01T14:35");
    expect(at(17, 59)).toBe("2027-01-01T17:59");
  });
  it("offers 10:00 tomorrow in the evening and at night", () => {
    expect(at(18, 0)).toBe("2027-01-01T10:00");
    expect(at(3, 5)).toBe("2027-01-01T10:00");
    expect(at(8, 59)).toBe("2027-01-01T10:00");
  });
});

describe("the deal window", () => {
  const [window] = Object.values(
    import.meta.glob<string>("./sections/DealWindow.tsx", {
      query: "?raw",
      import: "default",
      eager: true,
    }),
  );
  it("takes the due time of a new task from nextDue", () => {
    expect(window).toContain("useState(() => toLocalInput(nextDue(new Date())))");
  });
});

describe("toLocalInput", () => {
  it("writes the moment in the form of the date and time field", () => {
    expect(toLocalInput(new Date("2026-12-01T09:05+05:00"))).toBe("2026-12-01T09:05");
  });
});

describe("clockOptions", () => {
  it("lists 24 hours with a step of 30 minutes", () => {
    const options = clockOptions("10:00");
    expect(options).toHaveLength(48);
    expect([options[0], options[1], options[20], options[47]]).toEqual([
      "00:00",
      "00:30",
      "10:00",
      "23:30",
    ]);
  });

  it("keeps the hour of the number when it is off the step", () => {
    const options = clockOptions("09:45");
    expect(options).toHaveLength(49);
    expect(options.slice(19, 22)).toEqual(["09:30", "09:45", "10:00"]);
  });
});

test("дробное число по-русски: запятая, без лишних нулей, пропуск — тире", () => {
  expect(formatDecimal(2.456)).toBe("2,5");
  expect(formatDecimal(12)).toBe("12");
  expect(formatDecimal(100)).toBe("100");
  expect(formatDecimal(1000, 0)).toBe("1 000");
  expect(formatDecimal(0.04)).toBe("0");
  expect(formatDecimal(1234.5)).toBe("1 234,5");
  expect(formatDecimal(-0.5)).toBe("−0,5");
  // Знак минуса, а не дефис: дефис рвёт строку, и сумма остаётся без знака (T62, круг 72).
  expect(formatMoney("-2690400.50")).toBe("−2\u00a0690\u00a0400,50");
  expect(formatCount(-3)).toBe("−3");
  expect(formatDecimal(null)).toBe("—");
  expect(formatDecimal(undefined)).toBe("—");
});

test("секунды между моментами: нет конца — null, обратный порядок — 0", () => {
  expect(secondsBetween("2026-12-02T10:00:00Z", "2026-12-02T10:01:30Z")).toBe(90);
  expect(secondsBetween("2026-12-02T10:00:00Z", null)).toBeNull();
  expect(secondsBetween("2026-12-02T10:01:00Z", "2026-12-02T10:00:00Z")).toBe(0);
  expect(secondsBetween("плохо", "2026-12-02T10:00:00Z")).toBeNull();
});

describe("точка, тире и знак единицы", () => {
  // Обычный пробел перед знаком переносит его в начало строки: «· Решить до 25.12», «— все.», «₸».
  const sources = import.meta.glob<string>("./**/*.{ts,tsx}", {
    query: "?raw",
    import: "default",
    eager: true,
  });
  const files = Object.entries(sources).filter(([name]) => !name.includes(".test."));

  it("точка нигде не стоит после обычного пробела", () => {
    expect(files.length).toBeGreaterThan(80);
    const bad = files.flatMap(([name, text]) =>
      text
        .split("\n")
        .filter((line) => !/^\s*(\/\/|\*|\/\*|\{\/\*)/.test(line) && line.includes(" ·"))
        .map((line) => `${name}: ${line.trim()}`),
    );
    expect(bad).toEqual([]);
  });

  it("тире, стрелка, «₸», «%» и число после «ещё» держатся за слово слева", () => {
    const strings = files.filter(([name]) => name === "./strings.ts");
    expect(strings).toHaveLength(1);
    const lines = strings[0][1].split("\n").filter((line) => !/^\s*(\/\/|\*|\/\*)/.test(line));
    expect(lines.length).toBeGreaterThan(3000);
    const bad = lines
      .filter((line) => / — | → |, [₸%](?=[" ])|ещё \$\{/i.test(line))
      // Текст сообщения клиенту уходит в WhatsApp с обычными пробелами.
      .filter((line) => !/\$\{name\} — \$\{price\}|• Глазурь шоколадная/.test(line));
    expect(bad).toEqual([]);
  });
});

// 3 цифры после точки у суммы — разряды: «500.000 тг» записывалось как 500 ₸ (T62, круг 110).
describe("cleanMoney", () => {
  test.each([
    ["500.000", "500000"],
    ["500,000 тг", "500000"],
    ["1.234.567", "1234567"],
    ["1.234.567,50 ₸", "1234567.50"],
    ["1,234,567.5", "1234567.5"],
    ["12.500", "12500"],
    ["12 500,50", "12500.50"],
    ["12.50", "12.50"],
    ["0.500", "0.500"], // не разряды: сервер скажет «до 2 знаков»
    ["1.2.3", "1.2.3"],
    ["1.500.00", "1.500.00"], // 1 знак и для разрядов, и для тиынов: гадать нельзя
    ["1.500.0000", "1.500.0000"],
    ["", ""],
    ["дорого", "дорого"],
  ])("«%s» → «%s»", (text, clean) => {
    expect(cleanMoney(text)).toBe(clean);
  });

  test("поле суммы показывает, как CRM поняла число", () => {
    expect(groupSum("500.000")).toBe(formatMoney("500000"));
    expect(groupSum("12 500 тг")).toBe(formatMoney("12500"));
    expect(groupSum("1.234.567,5")).toBe(`${formatMoney("1234567")},5`);
  });

  test("у количества точка — дробь", () => {
    expect(cleanNumber("1.500")).toBe("1.500");
  });

  // Новое поле суммы с cleanNumber снова записало бы 500 ₸ вместо 500 тысяч.
  test("сумму читает только это правило", () => {
    const files = import.meta.glob("./**/*.{ts,tsx}", {
      query: "?raw",
      import: "default",
      eager: true,
    }) as Record<string, string>;
    const wrong =
      /(?:price|credit_limit|extra_cost|cap|threshold|amount): (?:cleanNumber|orZero)\(|"shipped_sum",\s*target: cleanNumber\(/;
    const code = Object.entries(files).filter(([path]) => !path.includes(".test."));
    expect(code.length).toBeGreaterThan(100);
    expect(wrong.test("sale_price: cleanNumber(draft.sale_price)")).toBe(true);
    expect(wrong.test('metric: "shipped_sum",\n target: cleanNumber(value)')).toBe(true);
    expect(code.filter(([, text]) => wrong.test(text)).map(([path]) => path)).toEqual([]);
    const reads = code.filter(([, text]) => text.includes("cleanMoney(")).map(([path]) => path);
    expect(reads.length).toBeGreaterThanOrEqual(6);
  });
});

// Число набирает человек: «0,5», «1 000», скопированное из 1С «1 250,5» (T62, круг 54).
describe("cleanNumber", () => {
  test.each([
    ["0,5", "0.5"],
    ["1 000", "1000"],
    [" 1\u00a0250,5 ", "1250.5"],
    ["7.5", "7.5"],
    ["", ""],
    ["12 шт", "12шт"], // не число: остаётся видно, что это не число
    ["12 500 ₸", "12500"], // вставка из экрана CRM, чата и Excel (T62, круг 63)
    ["12\u00a0500,50\u00a0₸", "12500.50"],
    ["12 500 тг.", "12500"],
    ["12 500 Тенге", "12500"],
    ["12 500 KZT", "12500"],
    ["15 %", "15"],
    ["₸", "₸"],
    ["-5 ₸", "-5₸"], // отрицательная сумма остаётся ошибкой
    ["12 000 000 ₽", "12000000₽"], // другая валюта — не тенге
  ])("«%s» → «%s»", (text, clean) => {
    expect(cleanNumber(text)).toBe(clean);
  });

  // Своя замена запятой в экране забывала пробелы, а «Образцы» забыли и запятую.
  test("запятую на точку меняет только это правило", () => {
    const files = import.meta.glob<string>(["./*.ts", "./sections/*.tsx", "./*.tsx"], {
      query: "?raw",
      import: "default",
      eager: true,
    });
    const own = Object.entries(files)
      .filter(([path]) => !path.includes(".test."))
      .filter(([, code]) => /replace\(\s*("," ?|\/,\/g?)\s*,\s*"\."/.test(code))
      .map(([path]) => path);
    expect(Object.keys(files).length).toBeGreaterThan(80);
    expect(own).toEqual(["./format.ts"]);
  });
});

// Старый Windows считает Алматы за UTC+6, сотрудник бывает в командировке: время в CRM от этого
// не меняется (T62, D-216).
describe("часы компании", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it.each(["Asia/Omsk", "Europe/Moscow", "Asia/Almaty", "Pacific/Auckland", "UTC"])(
    "устройство в поясе %s показывает то же время",
    (zone) => {
      vi.stubEnv("TZ", zone);
      const late = new Date("2026-12-31T18:40:00Z"); // 23:40 в Алматы
      expect(formatMoment(late.toISOString(), late)).toBe("31.12\u00a023:40");
      expect(formatStamp("2026-12-31T19:10:00Z")).toBe("01.01.2027\u00a000:10");
      expect(formatDate("2026-12-31T19:10:00Z")).toBe("01.01.2027");
      expect(today(late)).toBe("2026-12-31");
      expect(today(new Date("2026-12-31T19:10:00Z"))).toBe("2027-01-01");
      expect(toLocalInput(late)).toBe("2026-12-31T23:40");
      expect(fromLocalInput("2026-12-31T23:40")).toBe("2026-12-31T18:40:00.000Z");
      expect(toLocalInput(nextDue(late))).toBe("2027-01-01T10:00");
    },
  );

  it("пояс в тесте правда меняется", () => {
    vi.stubEnv("TZ", "Asia/Omsk");
    expect(new Date("2026-12-31T18:40:00Z").getHours()).toBe(0);
    vi.stubEnv("TZ", "UTC");
    expect(new Date("2026-12-31T18:40:00Z").getHours()).toBe(18);
  });

  it("экран не берёт часы устройства в обход format.ts", () => {
    const files = import.meta.glob<string>(
      ["./*.ts", "./*.tsx", "./sections/*.tsx", "!./*.test.ts"],
      {
        query: "?raw",
        import: "default",
        eager: true,
      },
    );
    expect(Object.keys(files).length).toBeGreaterThan(80);
    const local =
      /\.(?:getHours|getMinutes|getTimezoneOffset|toLocale(?:Time|Date)?String)\(|new Date\(\)\.(?:get|toISO)/;
    const found = Object.entries(files)
      .flatMap(([file, text]) => text.split("\n").map((line) => [file, line.trim()] as const))
      .filter(([, line]) => local.test(line) && !line.startsWith("//"));
    // Имя месяца и сумма на сайте — не часы.
    expect(found.map(([file]) => file)).toEqual(["./format.ts", "./site.ts"]);
  });
});

describe("shiftDay", () => {
  it("сдвигает день через конец месяца и года", () => {
    expect(shiftDay("2026-12-31", 1)).toBe("2027-01-01");
    expect(shiftDay("2026-03-01", -1)).toBe("2026-02-28");
  });
});

test("поиск на экране: слова в любом порядке, казахские буквы и «ё» — как на русской раскладке", () => {
  expect(says("Глазурь белая, жёлтая", "ЖЕЛТ глаз")).toBe(true);
  expect(says("Таңғы нан", "нан  тангы")).toBe(true);
  expect(says("Тангы нан", "таңғы")).toBe(true);
  expect(says("Глазурь белая", "глазурь соль")).toBe(false);
  expect(says("Глазурь", "  ")).toBe(true);
  // Набрали не в той раскладке (D-356): «ukfpehm» — «глазурь», «ЫФМФЕ» — «savat».
  expect(says("Глазурь белая", "ukfpehm <tkfz")).toBe(true);
  expect(says("Пудра нетающая Savat", "ЫФМФЕ")).toBe(true);
  // Короткое слово не меняем: «gel» стало бы «пуд» и нашло пудру.
  expect(says("Пудра нетающая", "gel")).toBe(false);
});

describe("fold", () => {
  it("equals Kazakh and Russian letters and ignores the case", () => {
    expect(fold("Нан ҮЙІ Ақ-Өзен")).toBe("нан уйи ак-озен");
    expect(fold("Мёд")).toBe(fold("МЕД"));
    expect(fold("Мука 50 kg")).toBe("мука 50 kg");
  });

  it("keeps the same letters as the server", () => {
    const [server] = Object.values(
      import.meta.glob<string>("../../backend/config/text.py", {
        query: "?raw",
        import: "default",
        eager: true,
      }),
    );
    const [, kazakh, russian] = server.match(/KAZAKH = \("(.+?)", "(.+?)"\)/) ?? [];
    expect(kazakh).toHaveLength(11);
    expect(fold(kazakh)).toBe(russian);
  });

  it("is the only way the lists compare typed text", () => {
    const files = import.meta.glob<string>("./sections/*.tsx", {
      query: "?raw",
      import: "default",
      eager: true,
    });
    const own = Object.entries(files).filter(([, text]) =>
      /toLowerCase\(\)\s*\.includes\(/.test(text),
    );
    expect(Object.keys(files).length).toBeGreaterThan(40);
    expect(own.map(([path]) => path)).toEqual([]);
  });
});

describe("название в кавычках", () => {
  it("своих кавычек не удваивает", () => {
    expect(quoted("Мак")).toBe("«Мак»");
    for (const name of ["ТОО «Кафе Арай»", 'ТОО "Кафе Арай"', "Мак „Чехия“"])
      expect(quoted(name)).toBe(name);
  });

  it("в текстах экрана название в кавычки ставит только quoted", () => {
    const files = import.meta.glob<string>(["./strings.ts", "./*.tsx", "./sections/*.tsx"], {
      query: "?raw",
      import: "default",
      eager: true,
    });
    const bare = (text: string) => text.match(/«\$\{[^}]*\}»/g) ?? [];
    expect(bare("`Убрать «${name}»`")).toHaveLength(1);
    expect(Object.keys(files).length).toBeGreaterThan(40);
    expect(Object.values(files).flatMap(bare)).toEqual([]);
  });
});

test("номер документа 1С — как на бумаге, без нулей впереди", () => {
  expect(["00000004772", "0", "000", "АЛ00-000123", "4772", ""].map(onecNumber)).toEqual([
    ...["4772", "0", "0", "АЛ00-000123", "4772", ""],
  ]);
  const { onecSale: s, onecBill: b } = t.orders;
  const n = "00000004772";
  const texts = [s.done("Н", n), s.posted("Н", n), s.notPosted("Н", n, "р"), s.old("Н", n)];
  texts.push(s.left("Н", n), s.gone("Н", n), b.done(n), b.lost(n), b.old(n));
  texts.push(t.payments.waybill(n), t.payments.bill(n), t.payments.found(n));
  texts.push(t.payments.onecPay(n, "", "", ""), t.clients.acts.status.done(n));
  expect(texts.filter((text) => !/(?<!\d)4772/.test(text))).toEqual([]);
});

test("текст в другой раскладке", () => {
  expect(otherLayout("vfrf")).toBe("мака");
  expect(otherLayout("[kt,")).toBe("хлеб"); // на латинице тут 2 буквы и 2 знака
  expect(otherLayout("{KT< He;tq")).toBe("хлеб ружей");
  expect(otherLayout("Ифкн Сфддуифге")).toBe("bary callebaut");
  // Буквы обоих видов, число, короткое слово и пустая строка остаются как есть.
  for (const kept of ["какао Barry", "8 700 123 45 67", "gel", "сок", "", "  "])
    expect(otherLayout(kept)).toBe("");
});
