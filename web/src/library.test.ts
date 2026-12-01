import { describe, expect, it } from "vitest";
import { KIND_ICONS, LIBRARY_KINDS, validLine } from "./library";
import { t } from "./strings";

describe("база файлов", () => {
  it("у каждого вида файла есть значок и подпись", () => {
    for (const kind of LIBRARY_KINDS) {
      expect(KIND_ICONS[kind]).toBeTruthy();
      expect(t.libraryKinds[kind]).toBeTruthy();
    }
  });

  it("строка срока: нет срока, действует, истёк", () => {
    expect(validLine({ valid_until: null, expired: false })).toBe("");
    expect(validLine({ valid_until: "2027-03-01", expired: false })).toBe(
      "действует до 01.03.2027",
    );
    expect(validLine({ valid_until: "2025-12-31", expired: true })).toBe("срок истёк 31.12.2025");
  });
});
