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

export type Recorded = { blob: Blob; url: string; seconds: number; type: string };
export type MicProblem = "denied" | "missing" | "failed";

// Код отказа браузера → причина для экрана.
export function micProblem(name: string): MicProblem {
  if (name === "NotAllowedError" || name === "SecurityError") return "denied";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "missing";
  return "failed";
}

// Запись с микрофона. seconds — null, пока запись не идёт.
export function useRecorder(
  onDone: (voice: Recorded) => void,
  onError: (problem: MicProblem) => void,
) {
  const [seconds, setSeconds] = useState<number | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const timer = useRef<number | null>(null);
  const dropped = useRef(false);
  const started = useRef(0);

  const finish = useCallback(() => {
    if (timer.current !== null) window.clearInterval(timer.current);
    timer.current = null;
    setSeconds(null);
  }, []);

  const stop = useCallback(() => {
    if (recorder.current?.state === "recording") recorder.current.stop();
  }, []);

  const drop = useCallback(() => {
    dropped.current = true;
    stop();
  }, [stop]);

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
    started.current = performance.now();
    rec.ondataavailable = (event) => {
      if (event.data.size > 0) chunks.push(event.data);
    };
    rec.onstop = () => {
      stream.getTracks().forEach((track) => track.stop());
      const length = (performance.now() - started.current) / 1000;
      recorder.current = null;
      finish();
      if (dropped.current || chunks.length === 0) return;
      const blob = new Blob(chunks, { type: rec.mimeType || type });
      onDone({ blob, url: URL.createObjectURL(blob), seconds: length, type: blob.type });
    };
    recorder.current = rec;
    rec.start(1000);
    setSeconds(0);
    timer.current = window.setInterval(() => {
      const passed = (performance.now() - started.current) / 1000;
      setSeconds(passed);
      if (passed >= MAX_SECONDS) stop(); // запись не длиннее 3 минут
    }, 250);
  }

  // Экран закрыли посреди записи: микрофон выключается, запись не сохраняется.
  useEffect(() => drop, [drop]);

  return { seconds, start, stop };
}
