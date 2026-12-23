import { describe, expect, it } from "vitest";
import { actPeriod, actStatus, actWaiting, defaultPeriod } from "./acts";
import type { ClientAct } from "./types";

const act = (status: ClientAct["status"], extra: Partial<ClientAct> = {}): ClientAct => ({
  id: 1,
  start: "2026-01-01",
  end: "2026-12-04",
  status,
  number: "",
  error: "",
  created_at: "2026-12-04T10:00:00Z",
  done_at: null,
  ...extra,
});

describe("акт сверки", () => {
  it("называет состояние и причину ошибки 1С словами", () => {
    expect(actStatus(act("queued"))).toBe("ждёт обмена с\u00a01С");
    expect(actStatus(act("done", { number: "00000000001" }))).toBe(
      "готов, №\u00a000000000001 в\u00a01С",
    );
    expect(actStatus(act("failed", { error: "closed_period" }))).toBe(
      "не сформирован: период в\u00a01С закрыт",
    );
    expect(actStatus(act("failed", { error: "new_code" }))).toBe("не сформирован: new_code");
  });

  it("ждёт, пока есть акт в работе", () => {
    expect(actWaiting([act("done"), act("taken")])).toBe(true);
    expect(actWaiting([act("done"), act("failed")])).toBe(false);
    expect(actWaiting([])).toBe(false);
  });

  it("берёт период с начала года и пишет его датами", () => {
    expect(defaultPeriod("2026-12-04")).toEqual({ start: "2026-01-01", end: "2026-12-04" });
    expect(defaultPeriod("2027-02-01")).toEqual({ start: "2027-01-01", end: "2027-02-01" });
    // Январь: сверяют прошлый год, а не 4 дня нового.
    expect(defaultPeriod("2027-01-04")).toEqual({ start: "2026-01-01", end: "2026-12-31" });
    expect(defaultPeriod("2027-01-31")).toEqual({ start: "2026-01-01", end: "2026-12-31" });
    expect(actPeriod(act("done"))).toBe("01.01.2026 – 04.12.2026");
  });
});
