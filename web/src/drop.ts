// Файл, который тащат мышью (T62, круг 58). В WhatsApp на компьютере снимок и документ бросают прямо
// в диалог. Мимо диалога браузер открывал брошенный файл вместо CRM, и открытое окно пропадало.
import { useEffect, useRef, useState } from "react";

const hasFiles = (event: DragEvent) => event.dataTransfer?.types.includes("Files") ?? false;
const isFileField = (target: EventTarget | null) =>
  target instanceof HTMLInputElement && target.type === "file";

// Весь экран: файл мимо места для него не открывается. Поле выбора файла принимает его само.
export function guardDrop(): () => void {
  const stop = (event: DragEvent) => {
    if (event.defaultPrevented || !hasFiles(event) || isFileField(event.target)) return;
    event.preventDefault();
    event.dataTransfer!.dropEffect = "none";
  };
  window.addEventListener("dragover", stop);
  window.addEventListener("drop", stop);
  return () => {
    window.removeEventListener("dragover", stop);
    window.removeEventListener("drop", stop);
  };
}

// Место для файлов: блок, внутри которого стоит якорь. Возвращает «файл над местом».
export function useDropPlace(
  anchor: { current: HTMLElement | null },
  place: string,
  on: boolean,
  take: (files: File[]) => void,
): boolean {
  const [over, setOver] = useState(false);
  const latest = useRef(take);
  useEffect(() => {
    latest.current = take;
  });
  useEffect(() => {
    const box = anchor.current?.closest<HTMLElement>(place);
    if (!on || !box) return;
    const move = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      event.dataTransfer!.dropEffect = "copy";
      setOver(true);
    };
    const leave = (event: DragEvent) => {
      if (!box.contains(event.relatedTarget as Node | null)) setOver(false);
    };
    const drop = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      setOver(false);
      latest.current(Array.from(event.dataTransfer!.files));
    };
    box.addEventListener("dragover", move);
    box.addEventListener("dragleave", leave);
    box.addEventListener("drop", drop);
    return () => {
      box.removeEventListener("dragover", move);
      box.removeEventListener("dragleave", leave);
      box.removeEventListener("drop", drop);
      setOver(false);
    };
  }, [anchor, place, on]);
  return over;
}
