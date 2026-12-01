import { describe, expect, it } from "vitest";
import { codeAt } from "./totp";

// RFC 6238, приложение B: ключ «12345678901234567890», 6 цифр, SHA1.
describe("codeAt", () => {
  it("даёт коды RFC 6238", () => {
    const secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ";
    expect(codeAt(secret, Math.floor(59 / 30))).toBe("287082");
    expect(codeAt(secret, Math.floor(1111111109 / 30))).toBe("081804");
    expect(codeAt(secret, Math.floor(2000000000 / 30))).toBe("279037");
  });
});
