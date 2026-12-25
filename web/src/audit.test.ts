import { describe, expect, it } from "vitest";
import {
  AUDIT_GROUPS,
  actionCodes,
  auditViews,
  detailLabel,
  detailRows,
  detailText,
  emptyHint,
  fieldValue,
  objectTarget,
  objectText,
  targetText,
  personText,
} from "./audit";
import dockerfile from "../../backend/Dockerfile?raw";
import { stageWords } from "./deals";
import css from "./sections.css?raw";
import { t } from "./strings";

describe("журнал действий", () => {
  it("называет объект записи по-русски", () => {
    expect(objectText({ object_type: "orders.order", object_id: "12" })).toBe(
      "Заказ\u00a0№\u00a012",
    );
    expect(objectText({ object_type: "new.thing", object_id: "3" })).toBe(
      "new.thing\u00a0№\u00a03",
    );
    expect(objectText({ object_type: "", object_id: "" })).toBe("");
    // Заказ, клиент и диалог открываются из записи. Остальное и кривой номер — нет.
    expect(objectTarget({ object_type: "orders.order", object_id: "12" })).toEqual(["order", 12]);
    expect(objectTarget({ object_type: "clients.client", object_id: "5" })).toEqual(["client", 5]);
    expect(objectTarget({ object_type: "channels.dialog", object_id: "7" })).toEqual(["dialog", 7]);
    expect(objectTarget({ object_type: "agent.skill", object_id: "7" })).toBeNull();
    expect(objectTarget({ object_type: "orders.order", object_id: "" })).toBeNull();
  });

  it("пишет значение подробностей словами", () => {
    expect([true, false, null, "", []].map(fieldValue)).toEqual(["да", "нет", "—", "—", "—"]);
    expect(fieldValue(0)).toBe("0");
    expect(detailText("a.b", "title", ["Почта", 2])).toBe("Почта, 2");
    expect(detailText("a.b", "title", [])).toBe("—");
    // Незнакомая часть не прячется: код поля и значение как есть.
    expect(detailText("a.b", "title", [{ zzz: 1 }])).toBe("zzz:\u00a01");
    expect(detailText("a.b", "title", {})).toBe("—");
  });

  it("у каждой группы есть подпись представления", () => {
    expect(Object.keys(AUDIT_GROUPS).sort()).toEqual(Object.keys(t.audit.views).sort());
  });

  it("представления журнала идут за меню роли", () => {
    expect(auditViews(["payments", "audit"])).toEqual(["all", "access", "orders"]);
    expect(auditViews(["my_day", "orders", "products", "reports", "audit"])).toEqual([
      "all",
      "access",
      "orders",
      "catalog",
    ]);
    // Менеджер решает черновики агента в «Сообщениях»: раздела «Агент» у него нет.
    expect(auditViews(["chat", "audit"])).toEqual(["all", "access", "chat", "agent"]);
    // Директор читает чужие записи: ему — все группы, даже без раздела «Сообщения».
    expect(auditViews(["orders", "access", "audit"])).toEqual(Object.keys(AUDIT_GROUPS));
  });

  it("каждое действие журнала входит в 1 группу представлений", () => {
    const owner = new Map<string, string>();
    for (const [group, modules] of Object.entries(AUDIT_GROUPS)) {
      for (const name of modules.split(",").filter(Boolean)) {
        expect(owner.has(name), `${name} в 2 группах`).toBe(false);
        owner.set(name, group);
      }
    }
    const lost = Object.keys(t.auditActions).filter((action) => !owner.has(action.split(".")[0]));
    expect(lost).toEqual([]);
  });

  it("код в подробностях читается словом, текст человека не меняется", () => {
    expect(detailText("campaigns.chain_saved", "trigger", "return")).toBe(
      "Открыта сделка «Возврат клиента»",
    );
    expect(detailText("deals.created", "funnel", "return")).toBe("Возврат клиента");
    expect(detailText("orders.moved", "to", "payment")).toBe("Оплата");
    // Название «draft» написал человек: это не код.
    expect(detailText("campaigns.saved", "title", "draft")).toBe("draft");
    expect(detailText("orders.moved", "to", "unknown_stage")).toBe("unknown_stage");
    expect(detailText("orders.moved", "to", "toString")).toBe("toString");
    expect(detailText("orders.moved", "total", true)).toBe("да");
  });

  it("называет запись именем, а номер оставляет там, где его видно на экранах", () => {
    const named = (object_type: string, object_id: string, object_name: string) =>
      objectText({ object_type, object_id, object_name });
    expect(named("clients.client", "114", "Кафе «Арай»")).toBe("Клиент\u00a0· Кафе «Арай»");
    expect(named("orders.order", "327", "Кафе «Арай»")).toBe(
      "Заказ\u00a0№\u00a0327\u00a0· Кафе «Арай»",
    );
    expect(named("claims.claim", "2", "Самал")).toBe("Претензия\u00a0№\u00a02\u00a0· Самал");
    // Диалог без имени назван номером: он написан, как в «Сообщениях».
    expect(named("channels.dialog", "7", "+77010000009")).toBe(
      "Диалог\u00a0· +7\u00a0701\u00a0000\u00a000\u00a009",
    );
    // Записи уже нет: остаётся номер.
    expect(named("clients.client", "114", "")).toBe("Клиент\u00a0№\u00a0114");
  });

  it("документ 1С назван заказом или клиентом: номер задания похож на номер накладной", () => {
    const row = { object_type: "onec.writetask", object_id: "10", object_name: "" };
    const sale = { ...row, data: { order: 343, base: "main" } };
    expect(objectText(sale)).toBe("Документ в\u00a01С\u00a0· Заказ\u00a0№\u00a0343");
    expect([objectTarget(sale), targetText(sale)]).toEqual([
      ["order", 343],
      "Заказ\u00a0№\u00a0343",
    ]);
    const act = { ...row, object_type: "onec.acttask", data: { client: 114 } };
    const known = { ...act, names: { client: "Кафе «Арай»" } };
    expect(objectText(known)).toBe("Акт сверки из\u00a01С\u00a0· Кафе «Арай»");
    expect([objectTarget(known), targetText(known)]).toEqual([["client", 114], "Кафе «Арай»"]);
    // Клиента уже нет: номера задания всё равно нет.
    expect([objectText(act), targetText(act)]).toEqual(Array(2).fill("Акт сверки из\u00a01С"));
    expect(objectTarget({ ...row, data: {} })).toBeNull();
  });

  it("настройки читаются словами: срок этапа, ритм, часы и дни", () => {
    const say = (key: string, item: unknown) =>
      `${detailLabel(key, item)}: ${detailText("x.y", key, item)}`.replaceAll("\u00a0", " ");
    expect(say("stage:growth:offer", { before: null, after: 7200 })).toBe(
      "Срок: Развитие клиента, Предложение: Было: без срока; Стало: 5 дн.",
    );
    expect(say("stage:new_client:new", { before: 15, after: 120 })).toBe(
      "Срок: Новый клиент, Новый лид: Было: 15 мин; Стало: 2 ч",
    );
    expect(say("rhythm:factor", { before: "1.5", after: "2.0" })).toBe(
      "Порог = ритм × множитель: Было: 1,5; Стало: 2",
    );
    expect(say("rhythm:min_days", { before: 7, after: 14 })).toBe(
      "Порог не меньше, дней: Было: 7; Стало: 14",
    );
    expect(say("hours", ["09:00", "18:00"])).toBe("Часы рассылки: 09:00–18:00");
    expect(say("mailing_pause", [5, 10])).toBe("Рассылка: пауза, минут: 5–10");
    expect(say("send_days", "135")).toBe("Дни рассылки: Пн, Ср, Пт");
    expect(say("effort", "medium")).toBe("Уровень усилия: средний — для переписки");
    // Незнакомый этап остаётся кодом: журнал ничего не прячет.
    expect(detailLabel("stage:new:thing", null)).toBe("Срок: new, thing");
  });

  it("имена от сервера стоят вместо номеров, и во вложенных данных тоже", () => {
    const names = { client: "Кафе «Арай»", "after.price_type_id": "Оптовая" };
    expect(detailText("deals.created", "client", 114, names)).toBe("Кафе «Арай»");
    expect(detailText("deals.created", "owner", 22, names)).toBe("22");
    const after = {
      docs: "on_request",
      credit_limit: "1500000.00",
      deferral_days: 14,
      price_type_id: 3,
    };
    expect(detailText("orders.terms_changed", "after", after, names)).toBe(
      "Документы:\u00a0По запросу; Кредитный лимит:\u00a01\u00a0500\u00a0000\u00a0₸; " +
        "Отсрочка, дней:\u00a014; Тип цен:\u00a0Оптовая",
    );
    // Задача этапа приходит кодом, своя задача — словами человека.
    expect(detailText("deals.task_done", "task", 131, { task: "new_client_new" })).toBe(
      t.dealTasks.new_client_new,
    );
    expect(detailText("deals.task_done", "task", 131, { task: "Позвонить" })).toBe("Позвонить");
    // Чужое поле объекта не принимается за имя.
    expect(detailText("a.b", "toString", 5, names)).toBe("5");
  });

  it("коды, дни, суммы и размеры читаются как на экранах", () => {
    const said: [string, string, unknown, string][] = [
      ["clients.updated", "fields", ["city", "note"], "Город, Заметка"],
      ["deals.facts_changed", "fields", ["supplier"], "Текущий поставщик"],
      ["orders.submitted", "checks", ["no_terms", "no_price"], "нет условий клиента, нет цены"],
      ["deals.created", "signals", ["drop"], "сумма заказов упала"],
      ["clients.merged", "reasons", ["same_bin"], "общий БИН"],
      ["deals.stage_changed", "by", "claims", "Претензия"],
      ["reports.exported", "panel", "debts", "Долги"],
      ["reports.exported", "start", "2026-12-01", "01.12.2026"],
      ["plans.saved", "month", "2026-12-01", "декабрь 2026 г."],
      ["orders.paid", "total", "67500.00", "67\u00a0500\u00a0₸"],
      ["library.uploaded", "size", 1048576, "1,0\u00a0МБ"],
      ["chat.voice_transcribed", "seconds", 9.079, "9,08"],
      ["demand.arrived", "free", "120.500", "120,5"],
      ["console.secret_set", "name", "site_key", "Ключ сайта"],
      ["clients.created", "name", "site_key", "site_key"],
      ["access.section_changed", "code", "orders", t.menu.orders],
      ["catalog.main_set", "code", "00000099906", "00000099906"],
      ["agent.answered", "status", "handoff", "Передал человеку"],
      ["chat.voice_transcribed", "provider", "elevenlabs", "ElevenLabs"],
      ["onec.sync_finished", "mode", "changes", "только изменения"],
      // Этап сделки лежит без воронки: «offer», а не «growth_offer».
      ["deals.stage_changed", "from", "qualify", t.dealStages.new_client_qualify],
      ["deals.stage_changed", "to", "offer", "Предложение"],
      ["deals.reopened", "stage", "trial", "Тест"],
      ["orders.moved", "to", "reserve", t.orderStages.reserve],
      ["orders.cancelled", "reason", "client_refused", "Клиент отказался"],
      ["orders.paid", "source", "person", "отметил сотрудник"],
      ["claims.decided", "source", "warehouse", "Склад"],
      ["claims.decided", "source", "none", "Претензия не подтвердилась"],
      ["auth.login_failed", "reason", "unlock", "пароль на экране блокировки"],
      ["auth.login_failed", "reason", "code", "код второго фактора"],
      ["auth.login", "factor", "code", "код второго фактора"],
      ["agent.draft_made", "status", "ready", "готов"],
      ["onec.sale_queued", "base", "second", "Вторая"],
      ["chat.channel_changed", "mode", "send", "чтение и отправка"],
      ["site.published", "layout", "palette", "Палитра"],
      ["prices.downloaded", "format", "xlsx", "Excel"],
      ["library.updated", "fields", ["valid_until", "products"], "Действует до, Товары"],
      ["orders.line_reduced", "was", "50.000", "50"],
      ["orders.line_reduced", "now", "0.125", "0,125"],
      ["demand.waiting_added", "quantity", "2.5", "2,5"],
      // «Размер» кампании — число людей, у файла — байты.
      ["campaigns.launched", "size", 1, "1"],
      ["orders.document_added", "size", 1024, "1\u00a0КБ"],
      ["payments.auto_paid", "payments", ["second:probe-pay0", "probe-pay1"], "2"],
      ["user.changed", "role", ["manager", "cashier"], `${t.roles.manager}, ${t.roles.cashier}`],
    ];
    for (const [action, key, item, text] of said) {
      expect(detailText(action, key, item), `${action} ${key}`).toBe(text);
    }
  });

  it("«Было» стоит раньше «Стало»: база хранит поля по длине имени", () => {
    const keys = (data: object | null) => detailRows(data).map(([key]) => key);
    expect(keys({ to: "offer", from: "qualify", note: "" })).toEqual(["from", "to", "note"]);
    expect(keys({ order: 1, after: 2, before: 1 })).toEqual(["before", "order", "after"]);
    expect(keys({ end: "2026-12-31", start: "2026-12-01" })).toEqual(["start", "end"]);
    expect(keys(null)).toEqual([]);
    expect(detailText("a.b", "city", { after: "Астана", before: "Алматы" })).toBe(
      "Было:\u00a0Алматы; Стало:\u00a0Астана",
    );
  });

  it("подпись поля зависит от модуля: у кампании «Размер» — это получатели", () => {
    expect(detailLabel("size", 5, "campaigns.launched")).toBe("Получателей");
    expect(detailLabel("size", 5, "library.uploaded")).toBe(t.auditFields.size);
    expect(detailLabel("count", 2, "demand.supply")).toBe("Ждут клиентов");
    // Номер задания коннектору не похож на задачу сделки.
    expect(detailLabel("task", 10, "orders.onec_file_added")).toBe("Номер задания");
    expect(detailLabel("task", 10, "deals.task_done")).toBe(t.auditFields.task);
  });

  it("этап без воронки назван, только если такой этап есть", () => {
    const real = Object.keys(t.dealStages);
    for (const stage of Object.keys(stageWords))
      expect(
        real.some((code) => code.endsWith(`_${stage}`)),
        stage,
      ).toBe(true);
    expect(Object.keys(stageWords)).toHaveLength(22);
  });

  it("подпись поля «on»: день у ритма клиента, иначе «Включено»", () => {
    expect(detailLabel("on", "2026-12-30")).toBe(t.auditFields.day);
    expect(detailLabel("on", true)).toBe(t.auditFields.on);
    expect(detailLabel("zzz", 1)).toBe("zzz");
    // Обмен «пропустил» пересборку: данные те же. У повтора заказа это число строк.
    expect(detailLabel("skipped", true)).toBe(t.audit.unchanged);
    expect(detailLabel("skipped", 2)).toBe(t.auditFields.skipped);
  });
});

describe("поиск по журналу", () => {
  it("находит действие по русским словам в любом порядке", () => {
    expect(actionCodes("вход", "all").split(",")).toContain("auth.login");
    expect(actionCodes("  СОЗДАНА   сделка ", "all")).toBe("deals.created");
    expect(actionCodes("такого действия нет", "all")).toBe("");
  });

  it("берёт только группу представления", () => {
    const codes = actionCodes("создан", "sales").split(",");
    expect(codes).toContain("clients.created");
    expect(codes.filter((code) => code.startsWith("orders."))).toEqual([]);
  });

  it("1 буква и пустой запрос не ищут по действиям", () => {
    expect(["", " ", "а", " а "].map((text) => actionCodes(text, "all"))).toEqual(["", "", "", ""]);
  });

  it("самый длинный запрос входит в строку адреса сервера", () => {
    // Предел строки запроса задаёт backend/Dockerfile. Остальные фильтры — до 500 знаков.
    const limit = Number(/--limit-request-line (\d+)/.exec(dockerfile)?.[1]);
    const labels = Object.values(t.auditActions).map((label) => label.toLowerCase());
    const pairs = new Set(
      labels.flatMap((label) => [...label].map((_, at) => label.slice(at, at + 2))),
    );
    const longest = Math.max(
      ...[...pairs].map(
        (pair) => new URLSearchParams({ actions: actionCodes(pair, "all") }).toString().length,
      ),
    );
    expect(pairs.size).toBeGreaterThan(200);
    expect(longest).toBeLessThan(limit - 500);
    expect(longest).toBeGreaterThan(1000); // список и правда длинный: проверка не пустая
  });
});

describe("сотрудник в фильтре", () => {
  it("имя, а у тёзок — ещё и почта", () => {
    const people = [
      { email: "a@example.kz", name: "Дана" },
      { email: "b@example.kz", name: "Нурлан" },
      { email: "c@example.kz", name: "Дана" },
      { email: "d@example.kz", name: "d@example.kz" },
    ];
    expect(people.map((person) => personText(person, people))).toEqual([
      "Дана\u00a0· a@example.kz",
      "Нурлан",
      "Дана\u00a0· c@example.kz",
      "d@example.kz",
    ]);
  });
});

describe("столбцы журнала", () => {
  // «Заказ № 344 · Проба: Пекарня «Первый день»» занимал 3 строки в самом узком столбце.
  it("самый широкий — «Объект»", () => {
    const rule = /\.rows\.audit \.row \{\s*grid-template-columns: 132px ([^;]+) 18px;/.exec(css)!;
    const parts = [...rule[1].matchAll(/([\d.]+)fr/g)].map((part) => Number(part[1]));
    expect(parts).toHaveLength(3);
    const [who, action, object] = parts;
    expect(object).toBeGreaterThan(action);
    expect(action).toBeGreaterThan(who);
  });
});

describe("emptyHint", () => {
  it("начало позже конца — не «событий не было»", () => {
    expect(emptyHint("2026-12-20", "2026-12-10", true)).toBe(t.audit.reversed);
    expect(emptyHint("2026-12-10", "2026-12-10", true)).toBe(t.audit.emptyHint);
    expect(emptyHint("2026-12-20", "", true)).toBe(t.audit.emptyHint);
    expect(emptyHint("", "2026-12-10", true)).toBe(t.audit.emptyHint);
    expect(emptyHint("", "", false)).toBeUndefined();
  });
});
