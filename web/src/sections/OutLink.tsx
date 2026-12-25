import { type ReactNode, useRef } from "react";

// Рука дрожит и при простом нажатии: сдвиг меньше — это нажатие.
const DRAG_PX = 4;

// Ссылка наружу: сайт и карта — в новой вкладке, почта и звонок — в своей программе. Адреса нет
// или он негодный — просто текст. draggable: мышь выделяет слова ссылки, а не тянет её (T62,
// круг 113).
export default function OutLink(props: { href: string; look?: string; children: ReactNode }) {
  const { href, look, children } = props;
  const pressed = useRef({ x: 0, y: 0 });
  if (!href) return <>{children}</>;
  const web = href.startsWith("http");
  return (
    <a
      className={look ? `link ${look}` : "link"}
      href={href}
      draggable={false}
      onMouseDown={(event) => {
        pressed.current = { x: event.clientX, y: event.clientY };
      }}
      onClick={(event) => {
        // Номер выделили, чтобы скопировать, и отпустили мышь на нём же: для браузера это
        // нажатие, и поверх CRM вставало бы окно звонка. С клавиатуры (detail 0) мыши нет.
        const { x, y } = pressed.current;
        const moved = Math.hypot(event.clientX - x, event.clientY - y) > DRAG_PX;
        if (event.detail > 0 && moved) event.preventDefault();
      }}
      target={web ? "_blank" : undefined}
      rel={web ? "noopener noreferrer" : undefined}
    >
      {children}
    </a>
  );
}
