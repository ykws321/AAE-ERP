import { describe, expect, it } from "vitest";
import { groupSecret } from "./secondFactor";

describe("groupSecret", () => {
  it("splits the key into groups of 4 without a trailing space", () => {
    expect(groupSecret("JBSWY3DPEHPK3PXP")).toBe("JBSW Y3DP EHPK 3PXP");
    expect(groupSecret("ABCDE")).toBe("ABCD E");
    expect(groupSecret("")).toBe("");
  });
});
