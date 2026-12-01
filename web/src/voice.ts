import { useCallback, useEffect, useRef, useState } from "react";

// Голосовое из системы: запись с микрофона браузера. Шлюз сам переводит запись в ogg/opus.
export const MAX_SECONDS = 180;
// 32 кбит/с: голос слышен ясно, 3 минуты записи — меньше 1 МБ.
const BITS_PER_SECOND = 32000;
// Порядок: ogg (Firefox), webm (Chrome, Edge), mp4 (Safari).
export const VOICE_TYPES = [
  "audio/ogg;codecs=opus",
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/mp4",
];

export function pickVoiceType(supported: (type: string) => boolean): string {
  return VOICE_TYPES.find((type) => supported(type)) ?? "";
}

// Время записи на экране: «0:07», «2:59».
export function clockText(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

// Имя файла для сервера. Вид записи сервер узнаёт по её первым байтам, имя — для удобства.
export function voiceFileName(type: string): string {
  if (type.startsWith("audio/ogg")) return "voice.ogg";
  if (type.startsWith("audio/mp4")) return "voice.m4a";
  return "voice.webm";
}

// Запись нужна микрофону: браузер даёт его только по HTTPS или на localhost.
export function canRecord(): boolean {
  return (
    typeof window !== "undefined" &&
    window.isSecureContext &&
    typeof MediaRecorder !== "undefined" &&
    Boolean(navigator.mediaDevices?.getUserMedia)
  );
}

// Chrome пишет запись webm без длины: плеер показывает 0:00. Переход в конец записи
// заставляет браузер прочитать её длину; потом плеер встаёт в начало.
export function fixDuration(audio: HTMLAudioElement) {
  if (Number.isFinite(audio.duration)) return;
  const back = () => {
    audio.removeEventListener("timeupdate", back);
    audio.currentTime = 0;
  };
  audio.addEventListener("timeupdate", back);
  audio.currentTime = Number.MAX_SAFE_INTEGER;
}

// Громкость 1 куска звука микрофона от 0 до 1: байты анализатора, тишина — 128.
export function levelOf(data: ArrayLike<number>): number {
  if (data.length === 0) return 0;
  let sum = 0;
  for (let index = 0; index < data.length; index += 1) {
    const value = (data[index] - 128) / 128;
    sum += value * value;
  }
  return Math.min(1, Math.sqrt(sum / data.length) * 4);
}

// Волна голосового: столько столбиков, сколько нужно экрану. Высота столбика — пик звука
// на его отрезке, самый громкий столбик — 1. Тишина — столбики 0.
export function peaksOf(samples: ArrayLike<number>, bars: number): number[] {
  const out = new Array<number>(bars).fill(0);
  if (samples.length === 0 || bars <= 0) return out;
  const step = samples.length / bars;
  for (let bar = 0; bar < bars; bar += 1) {
    const from = Math.floor(bar * step);
    const to = Math.max(from + 1, Math.floor((bar + 1) * step));
    let peak = 0;
    for (let index = from; index < to && index < samples.length; index += 1) {
      peak = Math.max(peak, Math.abs(samples[index]));
    }
    out[bar] = peak;
  }
  const top = Math.max(...out);
  return top > 0 ? out.map((value) => value / top) : out;
}

// Столбиков живой волны в строке записи.
export const LIVE_BARS = 40;

export type Recorded = { blob: Blob; url: string; seconds: number; type: string };
export type MicProblem = "denied" | "missing" | "failed";

// Код отказа браузера → причина для экрана.
export function micProblem(name: string): MicProblem {
  if (name === "NotAllowedError" || name === "SecurityError") return "denied";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "missing";
  return "failed";
}

// Запись с микрофона. seconds — null, пока запись не идёт. Пауза не входит во время записи.
// levels — громкость последних кусков звука для живой волны.
export function useRecorder(
  onDone: (voice: Recorded) => void,
  onError: (problem: MicProblem) => void,
) {
  const [seconds, setSeconds] = useState<number | null>(null);
  const [paused, setPaused] = useState(false);
  const [levels, setLevels] = useState<number[]>([]);
  const recorder = useRef<MediaRecorder | null>(null);
  const timer = useRef<number | null>(null);
  const dropped = useRef(false);
  // Время записи без пауз: сумма прошлых кусков и начало текущего куска (0 — пауза).
  const spent = useRef(0);
  const started = useRef(0);
  const ear = useRef<AudioContext | null>(null);

  const passed = useCallback(
    () => spent.current + (started.current ? (performance.now() - started.current) / 1000 : 0),
    [],
  );

  const finish = useCallback(() => {
    if (timer.current !== null) window.clearInterval(timer.current);
    timer.current = null;
    void ear.current?.close().catch(() => undefined);
    ear.current = null;
    setSeconds(null);
    setPaused(false);
    setLevels([]);
  }, []);

  const stop = useCallback(() => {
    const state = recorder.current?.state;
    if (state === "recording" || state === "paused") recorder.current?.stop();
  }, []);

  const drop = useCallback(() => {
    dropped.current = true;
    stop();
  }, [stop]);

  const pause = useCallback(() => {
    if (recorder.current?.state !== "recording") return;
    recorder.current.pause();
    spent.current = passed();
    started.current = 0;
    setPaused(true);
  }, [passed]);

  const resume = useCallback(() => {
    if (recorder.current?.state !== "paused") return;
    recorder.current.resume();
    started.current = performance.now();
    setPaused(false);
  }, []);

  async function start() {
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (problem) {
      onError(micProblem(problem instanceof Error ? problem.name : ""));
      return;
    }
    const type = pickVoiceType((value) => MediaRecorder.isTypeSupported(value));
    const options: MediaRecorderOptions = { audioBitsPerSecond: BITS_PER_SECOND };
    if (type) options.mimeType = type;
    const rec = new MediaRecorder(stream, options);
    const chunks: Blob[] = [];
    dropped.current = false;
    spent.current = 0;
    started.current = performance.now();
    // Живая волна: анализатор слушает тот же поток. Без него запись идёт, волны нет.
    let analyser: AnalyserNode | null = null;
    try {
      ear.current = new AudioContext();
      // Контекст звука после ожидания микрофона может стоять на паузе: волна была бы ровной.
      void ear.current.resume().catch(() => undefined);
      analyser = ear.current.createAnalyser();
      analyser.fftSize = 256;
      ear.current.createMediaStreamSource(stream).connect(analyser);
    } catch {
      analyser = null;
    }
    const data = new Uint8Array(analyser?.fftSize ?? 0);
    rec.ondataavailable = (event) => {
      if (event.data.size > 0) chunks.push(event.data);
    };
    rec.onstop = () => {
      stream.getTracks().forEach((track) => track.stop());
      const length = passed();
      recorder.current = null;
      finish();
      if (dropped.current || chunks.length === 0) return;
      const blob = new Blob(chunks, { type: rec.mimeType || type });
      onDone({ blob, url: URL.createObjectURL(blob), seconds: length, type: blob.type });
    };
    recorder.current = rec;
    rec.start(1000);
    setSeconds(0);
    setLevels([]);
    timer.current = window.setInterval(() => {
      if (rec.state !== "recording") return;
      const now = passed();
      setSeconds(now);
      if (analyser) {
        analyser.getByteTimeDomainData(data);
        const level = levelOf(data);
        setLevels((rows) => [...rows.slice(1 - LIVE_BARS), level]);
      }
      if (now >= MAX_SECONDS) stop(); // запись не длиннее 3 минут
    }, 100);
  }

  // Экран закрыли посреди записи: микрофон выключается, запись не сохраняется.
  useEffect(() => drop, [drop]);

  return { seconds, paused, levels, start, stop, drop, pause, resume };
}
