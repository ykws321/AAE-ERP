import { describe, expect, it } from "vitest";
import { actionGroups, rightNotes } from "./rights";
import type { Right } from "./rights";
import { t } from "./strings";

function right(code: string, extra: Partial<Right> = {}): Right {
  return {
    kind: "action",
    code,
    allowed: true,
    default: true,
    editable: true,
    locked: false,
    ...extra,
  };
}

describe("права ролей", () => {
  it("собирает действия в группы по началу кода, разделы пропускает", () => {
    const groups = actionGroups([
      right("orders", { kind: "section" }),
      right("orders.work"),
      right("deals.work"),
      right("orders.all"),
    ]);
    expect(groups.map((row) => [row.group, row.items.map((item) => item.code)])).toEqual([
      ["orders", ["orders.work", "orders.all"]],
      ["deals", ["deals.work"]],
    ]);
  });

  it("помечает изменённое право и причину запрета", () => {
    expect(rightNotes(right("orders.work"))).toEqual([]);
    expect(rightNotes(right("orders.all", { allowed: false }))).toEqual([t.access.rightsChanged]);
    expect(rightNotes(right("reports.export", { editable: false, locked: true }))).toEqual([
      t.access.rightsLocked,
    ]);
    expect(
      rightNotes(right("orders.pay", { allowed: false, default: false, editable: false })),
    ).toEqual([t.access.rightsNotYours]);
  });
});
