import { describe, expect, it } from "vitest";
import {
  AUDIT_GROUPS,
  auditViews,
  detailText,
  emptyHint,
  fieldValue,
  objectTarget,
  objectText,
} from "./audit";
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
    expect(fieldValue(["Почта", 2])).toBe("Почта, 2");
    expect(fieldValue({ before: 1 })).toBe('{"before":1}');
    expect(fieldValue([{ id: 1 }])).toBe('[{"id":1}]');
    expect(fieldValue(0)).toBe("0");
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
