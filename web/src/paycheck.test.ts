import { describe, expect, it } from "vitest";
import { money } from "./orders";
import {
  REMIND_KEY,
  REMIND_MS,
  onecPayText,
  onecText,
  readHiddenAt,
  remindDue,
  saveHiddenAt,
  stateText,
  stateTone,
  whoText,
} from "./paycheck";
import type { PayCheck } from "./types";

function row(extra: Partial<PayCheck> = {}): PayCheck {
  return {
    id: 1,
    day: "2026-12-07",
    order_id: 12,
    order_open: true,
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
    expect(stateText(row({ state: "paid", method: "kaspi_qr" }))).toBe("Оплачено\u00a0· Kaspi QR");
    expect(stateText(row({ state: "paid" }))).toBe("Оплачено");
    expect(stateText(row({ state: "waiting", wait_until: "2026-12-08" }))).toBe(
      "Ждём до 08.12.2026",
    );
    expect(stateText(row({ state: "unpaid" }))).toBe("Не оплачено");
  });

  it("называет, кто отметил", () => {
    expect(whoText(row())).toBe("");
    expect(whoText(row({ state: "paid", source: "onec" }))).toBe("CRM по оплате\u00a01С");
    expect(whoText(row({ state: "waiting", source: "terms" }))).toBe("CRM по отсрочке клиента");
    expect(whoText(row({ state: "unpaid", source: "person", checked_by: "Айгуль" }))).toMatch(
      /^Отметил: Айгуль, /,
    );
  });

  it("показывает частичную оплату 1С", () => {
    expect(onecText(row())).toBe("");
    expect(onecText(row({ total: "62000.00", onec_paid: "1000.00" }))).toBe(
      "В\u00a01С оплачено\u00a01\u00a0000\u00a0₸, осталось\u00a061\u00a0000\u00a0₸",
    );
    const text = (extra: object) =>
      onecText(row({ total: "62000.00", ...extra })).replaceAll("\u00a0", " ");
    // Вся сумма есть, а отметку сняли.
    expect(text({ onec_paid: "62000.00", state: "unpaid" })).toBe(
      "В 1С оплачено 62 000 ₸, осталось 0 ₸",
    );
    expect(text({ returned: "2000.00" })).toBe("В 1С возврат 2 000 ₸, осталось 60 000 ₸");
    expect(text({ onec_paid: "10000.00", returned: "2000.00" })).toBe(
      "В 1С оплачено 10 000 ₸, возврат 2 000 ₸, осталось 50 000 ₸",
    );
    // Клиент заплатил больше: деньги вернут или зачтут, отметка «Оплачено» этого не прячет.
    expect(text({ onec_paid: "65000.00", state: "paid" })).toBe(
      "В 1С оплачено 65 000 ₸, переплата 3 000 ₸",
    );
    expect(text({ onec_paid: "62000.00", returned: "2000.00", state: "unpaid" })).toBe(
      "В 1С оплачено 62 000 ₸, возврат 2 000 ₸, переплата 2 000 ₸",
    );
    expect(text({ state: "paid" })).toBe(""); // наличные: в 1С их ещё нет
    expect(onecText(row({ total: "62000.00", onec_paid: "62000.00", state: "paid" }))).toBe("");
  });

  it("возвращённый товар не зовёт отмечать (D-317)", () => {
    const back = row({
      ...{ state: "waiting", wait_until: "2026-12-08", source: "person", checked_by: "Айгуль" },
      ...{ returned: "62000.00", nothing_due: true },
    });
    expect([stateText(back), whoText(back), stateTone(back)]).toEqual([
      ...["Товар вернули", "Платить нечего, отметка не нужна", "back"],
    ]);
    expect(onecText(back).replaceAll("\u00a0", " ")).toBe("В 1С возврат 62 000 ₸, осталось 0 ₸");
    expect(stateTone(row({ state: "unpaid" }))).toBe("unpaid");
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
    expect(readHiddenAt(store, 5)).toBe(0);
    saveHiddenAt(store, at, 5);
    expect(readHiddenAt(store, 5)).toBe(at);
    expect(readHiddenAt(store, 6)).toBe(0); // «Скрыть» другого сотрудника не действует
    box.set(`${REMIND_KEY}.5`, "вчера");
    expect(readHiddenAt(store, 5)).toBe(0); // испорченное значение — полоса не держится
    expect(readHiddenAt(null, 5)).toBe(0);
  });

  it("подписывает оплату 1С в окне заказа", () => {
    const pay = { kind: "bank", number: "00000000001", day: "2026-12-07", total: "62000.00" };
    // Сумма — общим форматом денег (неразрывный пробел между разрядами).
    expect(onecPayText({ ...pay, currency: "398" })).toBe(
      `Оплата 1С №\u00a01 от 07.12.2026\u00a0· ${money("62000.00")}\u00a0· Банк`,
    );
    expect(onecPayText({ ...pay, kind: "cash", currency: "398" })).toMatch(/\u00a0· Касса$/);
    // 62 000 $ стояли как 62 000 ₸ (D-353). Валюту не указали — тенге; не узнали — не тенге.
    expect(onecPayText({ ...pay, currency: "840" })).toContain("62\u00a0000\u00a0$");
    expect(onecPayText({ ...pay, currency: "" })).toContain("62\u00a0000\u00a0₸");
    expect(onecPayText({ ...pay, currency: "?" })).toContain("62\u00a0000\u00a0?");
  });
});
