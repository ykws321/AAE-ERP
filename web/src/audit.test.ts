import { describe, expect, it } from "vitest";
import {
  AUDIT_GROUPS,
  actionCodes,
  auditViews,
  detailLabel,
  detailText,
  emptyHint,
  fieldValue,
  objectTarget,
  objectText,
  personText,
} from "./audit";
import dockerfile from "../../backend/Dockerfile?raw";
import { t } from "./strings";

describe("журнал действий", () => {
  it("называет объект записи по-русски", () => {
    expect(objectText({ object_type: "orders.order", object_id: "12" })).toBe("Заказ №\u00a012");
    expect(objectText({ object_type: "new.thing", object_id: "3" })).toBe("new.thing №\u00a03");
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
    expect(named("orders.order", "327", "Кафе «Арай»")).toBe("Заказ №\u00a0327\u00a0· Кафе «Арай»");
    expect(named("claims.claim", "2", "Самал")).toBe("Претензия №\u00a02\u00a0· Самал");
    // Диалог без имени назван номером: он написан, как в «Сообщениях».
    expect(named("channels.dialog", "7", "+77010000009")).toBe(
      "Диалог\u00a0· +7\u00a0701\u00a0000\u00a000\u00a009",
    );
    // Записи уже нет: остаётся номер.
    expect(named("clients.client", "114", "")).toBe("Клиент №\u00a0114");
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
      ["user.changed", "role", ["manager", "cashier"], `${t.roles.manager}, ${t.roles.cashier}`],
    ];
    for (const [action, key, item, text] of said) {
      expect(detailText(action, key, item), `${action} ${key}`).toBe(text);
    }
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

describe("emptyHint", () => {
  it("начало позже конца — не «событий не было»", () => {
    expect(emptyHint("2026-12-20", "2026-12-10", true)).toBe(t.audit.reversed);
    expect(emptyHint("2026-12-10", "2026-12-10", true)).toBe(t.audit.emptyHint);
    expect(emptyHint("2026-12-20", "", true)).toBe(t.audit.emptyHint);
    expect(emptyHint("", "2026-12-10", true)).toBe(t.audit.emptyHint);
    expect(emptyHint("", "", false)).toBeUndefined();
  });
});
