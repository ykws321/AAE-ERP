import { describe, expect, it } from "vitest";
import { AUDIT_GROUPS, objectText } from "./audit";
import { t } from "./strings";

describe("журнал действий", () => {
  it("называет объект записи по-русски", () => {
    expect(objectText({ object_type: "orders.order", object_id: "12" })).toBe("Заказ № 12");
    expect(objectText({ object_type: "new.thing", object_id: "3" })).toBe("new.thing № 3");
    expect(objectText({ object_type: "", object_id: "" })).toBe("");
  });

  it("у каждой группы есть подпись представления", () => {
    expect(Object.keys(AUDIT_GROUPS).sort()).toEqual(Object.keys(t.audit.views).sort());
  });
});
