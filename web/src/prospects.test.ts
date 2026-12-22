import { describe, expect, it } from "vitest";
import { emptyProspects } from "./prospects";

describe("пустой список компаний", () => {
  it("поиск без результата не зовёт загружать файл", () => {
    expect(emptyProspects(true, true)).toBe("По этому запросу компаний нет.");
    expect(emptyProspects(true, false)).toBe("По этому запросу компаний нет.");
  });

  it("«Загрузите файл» видит только тот, кто его загружает", () => {
    expect(emptyProspects(false, true)).toBe("Компаний нет. Загрузите файл 2ГИС.");
    expect(emptyProspects(false, false)).not.toContain("Загрузите");
  });
});
