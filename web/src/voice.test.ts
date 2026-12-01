import { describe, expect, it } from "vitest";
import { clockText, levelOf, micProblem, peaksOf, pickVoiceType, voiceFileName } from "./voice";

describe("вид записи голосового", () => {
  it("берёт первый вид, который знает браузер", () => {
    expect(pickVoiceType(() => true)).toBe("audio/ogg;codecs=opus");
    expect(pickVoiceType((type) => type.startsWith("audio/webm"))).toBe("audio/webm;codecs=opus");
    expect(pickVoiceType((type) => type === "audio/mp4")).toBe("audio/mp4");
  });

  it("браузер не знает ни 1 вид: выбор остаётся браузеру", () => {
    expect(pickVoiceType(() => false)).toBe("");
  });

  it("даёт имя файла по виду записи", () => {
    expect(voiceFileName("audio/ogg;codecs=opus")).toBe("voice.ogg");
    expect(voiceFileName("audio/webm;codecs=opus")).toBe("voice.webm");
    expect(voiceFileName("audio/mp4")).toBe("voice.m4a");
    expect(voiceFileName("")).toBe("voice.webm");
  });
});

describe("время записи", () => {
  it("пишет минуты и секунды", () => {
    expect(clockText(0)).toBe("0:00");
    expect(clockText(7.9)).toBe("0:07");
    expect(clockText(59.99)).toBe("0:59");
    expect(clockText(60)).toBe("1:00");
    expect(clockText(179.5)).toBe("2:59");
    expect(clockText(-3)).toBe("0:00");
  });
});

describe("отказ микрофона", () => {
  it("называет причину по коду браузера", () => {
    expect(micProblem("NotAllowedError")).toBe("denied");
    expect(micProblem("SecurityError")).toBe("denied");
    expect(micProblem("NotFoundError")).toBe("missing");
    expect(micProblem("OverconstrainedError")).toBe("missing");
    expect(micProblem("NotReadableError")).toBe("failed");
    expect(micProblem("")).toBe("failed");
  });
});

describe("громкость и волна голосового", () => {
  it("тишина — 0, сильный звук — до 1", () => {
    expect(levelOf(new Uint8Array(64).fill(128))).toBe(0);
    expect(levelOf([])).toBe(0);
    expect(levelOf(new Uint8Array(64).fill(255))).toBe(1);
    const quiet = levelOf(Uint8Array.from({ length: 64 }, (_, i) => (i % 2 ? 136 : 120)));
    expect(quiet).toBeGreaterThan(0);
    expect(quiet).toBeLessThan(0.5);
  });

  it("волна: пик на отрезке, самый громкий столбик — 1", () => {
    const samples = [0, 0.1, -0.5, 0.2, 0, 0, 0.25, -0.1];
    expect(peaksOf(samples, 4)).toEqual([0.2, 1, 0, 0.5]);
    expect(peaksOf(new Float32Array(10), 3)).toEqual([0, 0, 0]);
    expect(peaksOf([], 3)).toEqual([0, 0, 0]);
    expect(peaksOf([0.5], 0)).toEqual([]);
  });

  it("волна короче числа столбиков: каждый столбик берёт 1 значение", () => {
    expect(peaksOf([0.5, -1], 4)).toEqual([0.5, 0.5, 1, 1]);
  });
});
