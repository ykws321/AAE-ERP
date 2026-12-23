import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent, MouseEvent } from "react";
import { Pause, Play } from "lucide-react";
import { t } from "../strings";
import { ErrorLine } from "../ui";
import { clockText, fixDuration, peaksOf } from "../voice";

// Столбиков волны в пузыре голосового.
const BARS = 36;
// Волна до загрузки звука: ровная низкая линия.
const FLAT = new Array<number>(BARS).fill(0.15);
// Волна каждого файла считается 1 раз за сеанс страницы.
const waves = new Map<string, Promise<number[]>>();

function waveOf(src: string): Promise<number[]> {
  let wave = waves.get(src);
  if (!wave) {
    wave = fetch(src)
      .then((answer) => {
        if (!answer.ok) throw new Error(String(answer.status));
        return answer.arrayBuffer();
      })
      .then(async (bytes) => {
        const context = new AudioContext();
        try {
          const audio = await context.decodeAudioData(bytes);
          return peaksOf(audio.getChannelData(0), BARS).map((value) => Math.max(0.12, value));
        } finally {
          void context.close();
        }
      });
    // Ошибка не остаётся в памяти: следующий показ пробует снова.
    wave.catch(() => waves.delete(src));
    waves.set(src, wave);
  }
  return wave;
}

const WHATSAPP_VOICE = "audio/ogg; codecs=opus";

// Голосовое в ленте как в WhatsApp: кнопка, волна с ходом прослушивания и время.
// Волна грузится, когда пузырь виден на экране. Звук не читается — волна ровная, звук играет.
export default function VoicePlayer({ src }: { src: string }) {
  const audio = useRef<HTMLAudioElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const [bars, setBars] = useState<number[]>(FLAT);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [length, setLength] = useState(0);
  const [failed, setFailed] = useState("");

  useEffect(() => {
    const element = box.current;
    if (!element) return;
    let active = true;
    const watch = new IntersectionObserver((rows) => {
      if (!rows.some((row) => row.isIntersecting)) return;
      watch.disconnect();
      waveOf(src)
        .then((wave) => active && setBars(wave))
        .catch(() => undefined);
    });
    watch.observe(element);
    return () => {
      active = false;
      watch.disconnect();
    };
  }, [src]);

  function toggle() {
    const player = audio.current;
    if (!player) return;
    if (!player.paused) return player.pause();
    setFailed("");
    // AbortError — человек сам нажал «Пауза». Старый iPhone не знает формат голосовых WhatsApp:
    // «проверьте связь» отправляло бы искать не ту беду.
    player.play().catch((problem: Error) => {
      if (problem.name === "AbortError") return;
      const unknown = problem.name === "NotSupportedError" && !player.canPlayType(WHATSAPP_VOICE);
      setFailed(unknown ? t.chat.voiceUnknown : t.chat.voiceFailed);
    });
  }

  function seekTo(part: number) {
    const player = audio.current;
    if (!player || !Number.isFinite(player.duration) || player.duration <= 0) return;
    player.currentTime = Math.min(1, Math.max(0, part)) * player.duration;
    setTime(player.currentTime);
  }

  function seek(event: MouseEvent<HTMLDivElement>) {
    const area = event.currentTarget.getBoundingClientRect();
    seekTo((event.clientX - area.left) / area.width);
  }

  function step(event: KeyboardEvent<HTMLDivElement>) {
    const shift = { ArrowLeft: -0.05, ArrowRight: 0.05 }[event.key];
    if (shift === undefined || length <= 0) return;
    event.preventDefault();
    seekTo(time / length + shift);
  }

  const played = length > 0 ? time / length : 0;
  return (
    <>
      <div className="voice-player" ref={box}>
        <button
          className="voice-play"
          type="button"
          aria-label={playing ? t.chat.voicePause : t.chat.voicePlay}
          title={playing ? t.chat.voicePause : t.chat.voicePlay}
          onClick={toggle}
        >
          {playing ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}
        </button>
        <div
          className="voice-wave"
          role="slider"
          tabIndex={0}
          aria-label={t.chat.voiceSeek}
          aria-valuemin={0}
          aria-valuemax={Math.round(length)}
          aria-valuenow={Math.round(time)}
          aria-valuetext={clockText(time)}
          onClick={seek}
          onKeyDown={step}
        >
          {bars.map((value, index) => (
            <span
              key={index}
              className={index / bars.length < played ? "on" : undefined}
              style={{ height: `${Math.round(value * 100)}%` }}
            />
          ))}
        </div>
        <small className="num">{clockText(playing || time > 0 ? time : length)}</small>
        <audio
          ref={audio}
          src={src}
          preload="metadata"
          onLoadedMetadata={(event) => {
            fixDuration(event.currentTarget);
            if (Number.isFinite(event.currentTarget.duration))
              setLength(event.currentTarget.duration);
          }}
          onDurationChange={(event) => {
            if (Number.isFinite(event.currentTarget.duration))
              setLength(event.currentTarget.duration);
          }}
          onTimeUpdate={(event) => setTime(event.currentTarget.currentTime)}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onEnded={() => {
            setPlaying(false);
            setTime(0);
          }}
        />
      </div>
      {failed && <ErrorLine text={failed} />}
    </>
  );
}
