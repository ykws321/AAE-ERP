// Колесо мыши над полем с числом меняет само число: Chrome прибавляет или убавляет 1, а окно
// стоит на месте. Человек прокручивал настройки номера и менял предел отправки, не заметив (T62).
// Поле отпускает фокус, и колесо прокручивает окно. Стрелки на клавиатуре число меняют.
export function watchWheel(): () => void {
  const spin = (event: WheelEvent) => {
    const field = document.activeElement;
    if (field instanceof HTMLInputElement && field.type === "number" && field === event.target)
      field.blur();
  };
  document.addEventListener("wheel", spin, { passive: true, capture: true });
  return () => document.removeEventListener("wheel", spin, { capture: true });
}
