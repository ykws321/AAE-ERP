import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { cardPlace, findTarget, minutes } from "./guide";
import type { Chapter, GuideStep, Spot } from "./guide";
import { usePhone } from "./hooks";
import { useLayer } from "./place";
import { guideText, t } from "./strings";

const g = t.guide;
// Подсветка чуть шире места, на которое показывает.
const PAD = 6;

const same = (a: Spot | null, b: Spot | null) =>
  a === b ||
  (a !== null &&
    b !== null &&
    Math.abs(a.left - b.left) < 1 &&
    Math.abs(a.top - b.top) < 1 &&
    Math.abs(a.width - b.width) < 1 &&
    Math.abs(a.height - b.height) < 1);

// Место шага на экране. Раздел открылся, а список ещё едет: подсветка идёт за местом, пока шаг стоит.
function useSpot(step: GuideStep): Spot | null {
  const [spot, setSpot] = useState<Spot | null>(null);
  useEffect(() => {
    let frame = 0;
    let shown: Element | null = null;
    const look = () => {
      const target = findTarget(step.target);
      if (target && target !== shown) {
        shown = target;
        target.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
      const box = target?.getBoundingClientRect();
      const next = box && {
        left: Math.max(0, box.left - PAD),
        top: Math.max(0, box.top - PAD),
        width: Math.min(window.innerWidth, box.right + PAD) - Math.max(0, box.left - PAD),
        height: Math.min(window.innerHeight, box.bottom + PAD) - Math.max(0, box.top - PAD),
      };
      setSpot((now) => (same(now, next ?? null) ? now : (next ?? null)));
      frame = requestAnimationFrame(look);
    };
    look();
    return () => cancelAnimationFrame(frame);
  }, [step.target, step.key]);
  return spot;
}

// Обучение на экране (T103): затемнение, подсветка живого места и карточка шага.
export default function Tour(props: {
  chapter: Chapter;
  steps: GuideStep[];
  first: number;
  name: string;
  role: string;
  // Шаг встал на экран: каркас открывает его раздел и запоминает место.
  onStep: (step: GuideStep) => void;
  onEnd: (state: "done" | "skipped") => void;
  // Закрыли на полпути: следующее открытие CRM продолжит с этого шага.
  onPause: () => void;
}) {
  const { chapter, steps, onStep, onEnd, onPause } = props;
  const [at, setAt] = useState(props.first);
  const step = steps[Math.min(at, steps.length - 1)];
  const last = at >= steps.length - 1;
  const box = useRef<HTMLDialogElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const heading = useId();
  const words = useId();
  const phone = usePhone();
  const spot = useSpot(step);
  const [place, setPlace] = useState<{ left: number; top: number } | null>(null);
  const text = guideText(step.key, {
    phone,
    name: props.name,
    role: props.role,
    steps: steps.length,
    minutes: minutes(steps.length),
  });

  useLayer(true, onPause);
  // Открываем до расчёта места: у закрытого окна карточка размером 0, и она уезжала за край.
  useLayoutEffect(() => {
    const dialog = box.current;
    if (dialog && !dialog.open) dialog.showModal();
    card.current?.querySelector<HTMLElement>("[data-next]")?.focus();
  }, []);
  const showing = useRef(onStep);
  useLayoutEffect(() => {
    showing.current = onStep;
  });
  // Каркас пришёл с новым ответом сервера: шаг тот же, второй раз его не открываем и не записываем.
  const shown = useRef("");
  useEffect(() => {
    if (shown.current === step.key) return;
    shown.current = step.key;
    showing.current(step);
  }, [step]);

  // Карточку ставим после того, как известна её высота: текст шага бывает в 2 и в 6 строк.
  useLayoutEffect(() => {
    const set = () => {
      if (!card.current) return;
      const size = { width: card.current.offsetWidth, height: card.current.offsetHeight };
      const screen = { width: window.innerWidth, height: window.innerHeight };
      setPlace(cardPlace(spot, size, screen));
    };
    set();
    window.addEventListener("resize", set);
    return () => window.removeEventListener("resize", set);
  }, [spot, step, phone]);

  const next = () => (last ? onEnd("done") : setAt(at + 1));
  const back = () => setAt(Math.max(0, at - 1));

  return (
    <dialog
      ref={box}
      className="guide"
      aria-labelledby={heading}
      aria-describedby={words}
      onCancel={(event) => {
        event.preventDefault();
        onPause();
      }}
      onKeyDown={(event) => {
        if (event.key === "ArrowRight") next();
        else if (event.key === "ArrowLeft") back();
        else if (event.key === "Escape") onPause();
        else return;
        event.preventDefault();
        event.stopPropagation();
      }}
    >
      <div
        className={spot ? "guide-spot" : "guide-spot none"}
        style={
          spot
            ? { left: spot.left, top: spot.top, width: spot.width, height: spot.height }
            : undefined
        }
      />
      <div
        className="guide-card"
        ref={card}
        style={place ? { left: place.left, top: place.top } : { visibility: "hidden" }}
      >
        <div className="guide-head">
          <small className="num">{g.step(at + 1, steps.length)}</small>
          <button
            type="button"
            className="icon-button"
            aria-label={g.pause}
            title={g.pause}
            onClick={onPause}
          >
            <X aria-hidden="true" />
          </button>
        </div>
        <progress max={steps.length} value={at + 1} aria-hidden="true" />
        <div aria-live="polite">
          <div className="guide-words" key={step.key}>
            <h2 id={heading}>{text.title}</h2>
            <p id={words}>{text.text}</p>
          </div>
        </div>
        <div className="guide-actions">
          {!last && (
            <button type="button" className="link" onClick={() => onEnd("skipped")}>
              {g.skip}
            </button>
          )}
          <span className="guide-go">
            {at > 0 && (
              <button type="button" className="ghost compact" onClick={back}>
                {g.back}
              </button>
            )}
            <button type="button" className="primary compact" data-next onClick={next}>
              {last
                ? chapter === "start"
                  ? g.finish
                  : g.clear
                : at === 0
                  ? g.begin(chapter)
                  : g.next}
            </button>
          </span>
        </div>
      </div>
    </dialog>
  );
}
