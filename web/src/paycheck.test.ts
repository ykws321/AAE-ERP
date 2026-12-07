import { describe, expect, it } from "vitest";
import { money } from "./orders";
import {
  REMIND_KEY,
  REMIND_MS,
  docText,
  localToday,
  onecPayText,
  onecText,
  readHiddenAt,
  remindDue,
  saveHiddenAt,
  shiftDay,
  stateText,
  whoText,
} from "./paycheck";
import type { PayCheck } from "./types";

function row(extra: Partial<PayCheck> = {}): PayCheck {
  return {
    id: 1,
    day: "2026-12-07",
    order_id: 12,
    number: "",
    client_id: 3,
    client: "ТОО Кафе",
    total: "62000.00",
    state: "new",
    method: "",
    source: "",
    wait_until: null,
    note: "",
    onec_paid: "0.00",
    hint: "",
    owner: "",
    checked_by: "",
    checked_at: null,
    carried: false,
    ...extra,
  };
}

describe("проверка оплат", () => {
  it("называет отметку со способом и сроком", () => {
    expect(stateText(row())).toBe("Не проверено");
    expect(stateText(row({ state: "paid", method: "kaspi_qr" }))).toBe("Оплачено · Kaspi QR");
    expect(stateText(row({ state: "paid" }))).toBe("Оплачено");
    expect(stateText(row({ state: "waiting", wait_until: "2026-12-08" }))).toBe(
      "Ждём до 08.12.2026",
    );
    expect(stateText(row({ state: "unpaid" }))).toBe("Не оплачено");
  });

  it("называет, кто отметил", () => {
    expect(whoText(row())).toBe("");
    expect(whoText(row({ state: "paid", source: "onec" }))).toBe("CRM по оплате 1С");
    expect(whoText(row({ state: "waiting", source: "terms" }))).toBe("CRM по отсрочке клиента");
    expect(whoText(row({ state: "unpaid", source: "person", checked_by: "Айгуль" }))).toMatch(
      /^Отметил: Айгуль, /,
    );
  });

  it("показывает заказ, накладную и частичную оплату 1С", () => {
    expect(docText(row())).toBe("Заказ № 12");
    expect(docText(row({ order_id: null, number: "00000000004" }))).toBe(
      "Накладная 1С № 00000000004",
    );
    expect(docText(row({ number: "7" }))).toBe("Заказ № 12 · Накладная 1С № 7");
    expect(onecText(row())).toBe("");
    expect(onecText(row({ onec_paid: "1000.00" }))).toBe("В 1С оплачено 1 000 ₸");
    expect(onecText(row({ onec_paid: "62000.00", state: "paid" }))).toBe("");
  });

  it("напоминает снова через час после «Скрыть»", () => {
    const at = Date.UTC(2026, 11, 7, 10, 0);
    expect(remindDue(0, at)).toBe(true);
    expect(remindDue(at, at + REMIND_MS - 60_000)).toBe(false);
    expect(remindDue(at, at + REMIND_MS)).toBe(true);
    expect(remindDue(at + 60_000, at)).toBe(true); // часы устройства перевели назад
    const box = new Map<string, string>();
    const store = {
      getItem: (key: string) => box.get(key) ?? null,
      setItem: (key: string, value: string) => void box.set(key, value),
    };
    expect(readHiddenAt(store)).toBe(0);
    saveHiddenAt(store, at);
    expect(readHiddenAt(store)).toBe(at);
    box.set(REMIND_KEY, "вчера");
    expect(readHiddenAt(store)).toBe(0); // испорченное значение — плашка не держится
    expect(readHiddenAt(null)).toBe(0);
  });

  it("подписывает оплату 1С в окне заказа", () => {
    const pay = { kind: "bank", number: "00000000001", day: "2026-12-07", total: "62000.00" };
    // Сумма — общим форматом денег (неразрывный пробел между разрядами).
    expect(onecPayText({ ...pay, currency: "398" })).toBe(
      `Оплата 1С № 00000000001 от 07.12.2026 · ${money("62000.00")} · Банк`,
    );
    expect(onecPayText({ ...pay, kind: "cash", currency: "398" })).toMatch(/ · Касса$/);
  });

  it("сдвигает день через конец месяца и года", () => {
    expect(shiftDay("2026-12-31", 1)).toBe("2027-01-01");
    expect(shiftDay("2026-03-01", -1)).toBe("2026-02-28");
    expect(localToday(new Date(2026, 11, 7, 23, 30))).toBe("2026-12-07");
  });
});
