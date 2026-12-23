// Вопрос перед шагом, который нельзя вернуть (D-250). Окно браузера «Подтвердите действие» писало
// «ОК» и «Отмена» вместо названия шага, а после галочки «не показывать» молча отвечало «нет»:
// кнопка CRM переставала работать до обновления страницы. Окно рисует AskHost (ui.tsx).
export type Question = {
  // Вопрос целиком: «Удалить ключ?».
  title: string;
  // Что будет после «да».
  text?: string;
  // Кнопка согласия называет шаг, а не «ОК».
  yes: string;
  // Шаг стирает или останавливает: кнопка красная, фокус стоит на «Назад».
  danger?: boolean;
};

type Asker = (question: Question) => Promise<boolean>;
let asker: Asker | null = null;

export function setAsker(next: Asker | null): void {
  asker = next;
}

export async function askFirst(question: Question): Promise<boolean> {
  if (!asker) throw new Error("AskHost не стоит на экране: вопрос задать некому");
  return asker(question);
}
