// Код второго фактора для пробы в браузере: тот же расчёт, что в приложении кодов (RFC 6238).
import { createHmac } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
const STEP_SECONDS = 30;

function base32(secret: string): Buffer {
  let bits = "";
  for (const sign of secret.replace(/[\s=]/g, "").toUpperCase()) {
    const value = ALPHABET.indexOf(sign);
    if (value < 0) throw new Error(`base32: знак ${sign}`);
    bits += value.toString(2).padStart(5, "0");
  }
  const bytes = [];
  for (let at = 0; at + 8 <= bits.length; at += 8) bytes.push(parseInt(bits.slice(at, at + 8), 2));
  return Buffer.from(bytes);
}

export function codeAt(secret: string, step: number): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const digest = createHmac("sha1", base32(secret)).update(counter).digest();
  const offset = digest[digest.length - 1] & 0x0f;
  const value = digest.readUInt32BE(offset) & 0x7fffffff;
  return String(value % 1_000_000).padStart(6, "0");
}

export function stepNow(): number {
  return Math.floor(Date.now() / 1000 / STEP_SECONDS);
}

// Ключи и последний шаг каждой почты. Проекты Playwright идут в разных процессах: состояние в файле.
const STATE = join(tmpdir(), "aae-e2e-codes.json");
type State = Record<string, { secret: string; step: number }>;

function load(): State {
  return existsSync(STATE) ? (JSON.parse(readFileSync(STATE, "utf8")) as State) : {};
}

export function remember(email: string, secret: string, step: number) {
  writeFileSync(STATE, JSON.stringify({ ...load(), [email]: { secret, step } }));
}

export function knownSecret(email: string): string | undefined {
  return load()[email]?.secret;
}

// Код, который сервер ещё не видел: шаг новее последнего. Сервер берёт шаг с допуском +1.
export async function freshCode(email: string): Promise<string> {
  const known = load()[email];
  if (!known) throw new Error(`нет ключа для ${email}`);
  const step = Math.max(stepNow(), known.step + 1);
  while (step > stepNow() + 1) await new Promise((done) => setTimeout(done, 1000));
  remember(email, known.secret, step);
  return codeAt(known.secret, step);
}
