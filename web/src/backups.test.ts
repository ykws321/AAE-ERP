import { describe, expect, it } from "vitest";
import { backupBadge, backupLine, backupProblem, troubleText } from "./backups";
import { formatMoment } from "./format";
import { t } from "./strings";
import type { BackupState } from "./types";

const AT = "2026-12-01T02:30:00+05:00";
const FAILED_AT = "2026-12-02T02:30:00+05:00";

function state(extra: Partial<BackupState>): BackupState {
  return {
    state: "ok",
    finished_at: AT,
    error: "",
    last_ok_at: AT,
    last_ok_name: "2026-12-01_0230",
    size: 5767168,
    copies: 3,
    keep: 14,
    disk: null,
    ...extra,
  };
}

describe("карточка резервных копий", () => {
  it("называет время, размер и число последней целой копии", () => {
    expect(backupLine(state({}))).toBe(
      `${formatMoment(AT)}\u00a0· 5,5\u00a0МБ\u00a0· копий хранится:\u00a03`,
    );
    // 14 копий за 1 день — не 14 дней назад (D-359).
    expect(backupLine(state({ copies: 17, oldest_on: "2026-12-13" }))).toContain(
      "копий хранится:\u00a017, самая ранняя\u00a0— 13.12.2026",
    );
    expect(backupBadge(state({}))).toBe("state-working");
    expect(backupProblem(state({}))).toBe("");
  });

  it("показывает шаг, на котором копия не сделана, и прошлую целую копию", () => {
    const failed = state({ state: "failed", error: "crm_dump", finished_at: FAILED_AT });
    expect(backupProblem(failed)).toBe(
      `Копия не сделана ${formatMoment(FAILED_AT)}: база CRM не ответила.`,
    );
    expect(backupLine(failed)).toContain(formatMoment(AT));
    expect(backupBadge(failed)).toBe("state-failed");
    const strange = state({ state: "failed", error: "новый_код", finished_at: null });
    expect(backupProblem(strange)).toBe("Копия не сделана: причина не известна.");
  });

  it("предупреждает, когда новой копии нет дольше 26 часов", () => {
    const stale = state({ state: "stale" });
    expect(backupProblem(stale)).toContain("дольше 26\u00a0часов");
    expect(backupBadge(stale)).toBe("state-failed");
  });

  it("говорит, что копий нет или папка не подключена", () => {
    const none = state({ state: "none", last_ok_at: null, copies: 0 });
    expect(backupLine(none)).toBe("Целой копии ещё нет.");
    expect(backupBadge(none)).toBe("");
    expect(backupProblem(none)).toBe("");
    expect(backupLine(state({ state: "off", last_ok_at: null }))).toContain(
      "Папка копий не подключена",
    );
    expect(backupBadge(state({ state: "off" }))).toBe("");
  });
});

// Место на диске и копии в «Моём дне» владельца (D-246).
describe("беды сервера", () => {
  it("называет свободное место и что делать", () => {
    const text = troubleText({ kind: "disk", free: 13207024435, at: null });
    expect(text).toContain("свободно 12,3\u00a0ГБ.");
    expect(text).toContain("Удалите лишние файлы");
  });

  it("называет день последней копии или что её не было", () => {
    expect(troubleText({ kind: "backup", free: null, at: AT })).toBe(
      `Новой копии базы нет с\u00a0${formatMoment(AT)}.`,
    );
    expect(troubleText({ kind: "backup", free: null, at: null })).toBe("Целой копии базы ещё нет.");
  });

  it("называет молчащую службу заданий и сертификат, который не продлился", () => {
    const text = (kind: string, at: string | null) => troubleText({ kind, free: null, at });
    expect(text("jobs", AT)).toContain(`не отвечает с\u00a0${formatMoment(AT)}: сообщения`);
    expect(text("jobs", null)).toContain("Служба заданий не отвечает: сообщения");
    expect(text("certificate", "2027-03-22T04:59:12Z")).toContain("действует до\u00a022.03.2027.");
  });

  it("пишет терабайты, а не тысячи гигабайт", () => {
    expect(t.chat.size(1999 * 10 ** 9)).toBe("1,8\u00a0ТБ");
    expect(t.chat.size(1024 ** 4 - 1)).toContain("ГБ");
  });
});
