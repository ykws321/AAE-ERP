import { describe, expect, it, test } from "vitest";
import {
  clockOptions,
  formatCount,
  formatDecimal,
  formatDate,
  formatMoment,
  formatMoney,
  formatStamp,
  formatPack,
  formatPhone,
  fromMapping,
  secondsBetween,
  toLocalInput,
  toMapping,
} from "./format";

describe("formatPhone", () => {
  it("groups a Kazakhstan number", () => {
    expect(formatPhone("+77011234567")).toBe("+7 701 123 45 67");
  });
  it("keeps another number as it is", () => {
    expect(formatPhone("+996555123456")).toBe("+996555123456");
    expect(formatPhone("")).toBe("");
  });
});

describe("formatDate", () => {
  it("shows day, month, year", () => {
    expect(formatDate("2024-06-10")).toBe("10.06.2024");
    expect(formatDate("2026-11-30T15:00:00Z")).toBe("30.11.2026");
  });
  it("gives an empty text for no date", () => {
    expect(formatDate(null)).toBe("");
    expect(formatDate("soon")).toBe("");
  });
});

describe("formatCount", () => {
  it("groups digits and keeps small numbers", () => {
    expect(formatCount(12500)).toBe("12\u00a0500");
    expect(formatCount(1234567)).toBe("1\u00a0234\u00a0567");
    expect(formatCount(60)).toBe("60");
    expect(formatCount(0)).toBe("0");
  });
});

describe("formatMoney", () => {
  it("groups thousands and hides zero cents", () => {
    expect(formatMoney("3100.00")).toBe("3 100");
    expect(formatMoney("1234567.00")).toBe("1 234 567");
    expect(formatMoney("815")).toBe("815");
  });
  it("keeps real cents", () => {
    expect(formatMoney("3500.50")).toBe("3 500,50");
    expect(formatMoney("0.05")).toBe("0,05");
  });
});

describe("formatPack", () => {
  it("drops zeros after the point", () => {
    expect(formatPack("25.000", "кг")).toBe("25 кг");
    expect(formatPack("0.500", "л")).toBe("0,5 л");
    expect(formatPack("100", "г")).toBe("100 г");
  });
  it("gives an empty text for no pack", () => {
    expect(formatPack(null, "")).toBe("");
  });
});

describe("mapping", () => {
  const fields = ["name", "phone", "city"];
  it("turns column choices into the server form", () => {
    expect(toMapping(fields, { 1: "name", 3: "phone", 4: "" })).toEqual({
      name: 1,
      phone: 3,
      city: null,
    });
  });
  it("turns the server form into column choices and back", () => {
    const mapping = { name: 1, phone: 3, city: null };
    expect(fromMapping(mapping)).toEqual({ 1: "name", 3: "phone" });
    expect(toMapping(fields, fromMapping(mapping))).toEqual(mapping);
  });
});

describe("formatMoment", () => {
  it("shows day, month and time by the clock of the device", () => {
    // Момент собран из местных частей: тест не зависит от часового пояса.
    const moment = new Date(2026, 10, 30, 18, 5);
    expect(formatMoment(moment.toISOString())).toBe("30.11 18:05");
  });
  it("gives an empty text for a bad moment", () => {
    expect(formatMoment(null)).toBe("");
    expect(formatMoment("завтра")).toBe("");
  });
});

describe("formatStamp", () => {
  it("shows the year: the journal keeps records for years", () => {
    const moment = new Date(2026, 10, 30, 18, 5);
    expect(formatStamp(moment.toISOString())).toBe("30.11.2026 18:05");
  });
  it("gives an empty text for a bad moment", () => {
    expect(formatStamp("завтра")).toBe("");
  });
});

describe("toLocalInput", () => {
  it("writes the moment in the form of the date and time field", () => {
    expect(toLocalInput(new Date(2026, 11, 1, 9, 5))).toBe("2026-12-01T09:05");
  });
});

describe("clockOptions", () => {
  it("lists 24 hours with a step of 30 minutes", () => {
    const options = clockOptions("10:00");
    expect(options).toHaveLength(48);
    expect([options[0], options[1], options[20], options[47]]).toEqual([
      "00:00",
      "00:30",
      "10:00",
      "23:30",
    ]);
  });

  it("keeps the hour of the number when it is off the step", () => {
    const options = clockOptions("09:45");
    expect(options).toHaveLength(49);
    expect(options.slice(19, 22)).toEqual(["09:30", "09:45", "10:00"]);
  });
});

test("дробное число по-русски: запятая, без лишних нулей, пропуск — тире", () => {
  expect(formatDecimal(2.456)).toBe("2,5");
  expect(formatDecimal(12)).toBe("12");
  expect(formatDecimal(100)).toBe("100");
  expect(formatDecimal(1000, 0)).toBe("1 000");
  expect(formatDecimal(0.04)).toBe("0");
  expect(formatDecimal(1234.5)).toBe("1 234,5");
  expect(formatDecimal(-0.5)).toBe("-0,5");
  expect(formatDecimal(null)).toBe("—");
  expect(formatDecimal(undefined)).toBe("—");
});

test("секунды между моментами: нет конца — null, обратный порядок — 0", () => {
  expect(secondsBetween("2026-12-02T10:00:00Z", "2026-12-02T10:01:30Z")).toBe(90);
  expect(secondsBetween("2026-12-02T10:00:00Z", null)).toBeNull();
  expect(secondsBetween("2026-12-02T10:01:00Z", "2026-12-02T10:00:00Z")).toBe(0);
  expect(secondsBetween("плохо", "2026-12-02T10:00:00Z")).toBeNull();
});
