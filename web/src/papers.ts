// CRM с экрана «Домой» на iPhone живёт без кнопок браузера. Файл по ссылке занимал весь экран, и
// вернуться можно было, только закрыв приложение (WebKit 236943 и 290847). Там файл показывает
// окно CRM, а печатает, отправляет и сохраняет его меню iPhone (D-324). Окно рисует PaperHost.
export type Paper = { name: string; href?: string; blob?: Blob };

type Shower = (paper: Paper) => void;
let shower: Shower | null = null;

export function setShower(next: Shower | null): void {
  shower = next;
}

// Есть ли у приложения своё меню для файлов. navigator.standalone знает только Safari: Android
// открывает файл отдельным окном с кнопкой «Закрыть», компьютер — вкладкой.
export function boxedIn(): boolean {
  if ((navigator as Navigator & { standalone?: boolean }).standalone !== true) return false;
  const probe = new File(["%PDF"], "a.pdf", { type: "application/pdf" });
  return navigator.canShare?.({ files: [probe] }) ?? false;
}

// Нажали ссылку на файл CRM: адрес API, который открывает вкладка или скачивает браузер.
export function paperOf(target: EventTarget | null): Paper | null {
  const link = target instanceof Element ? target.closest("a[href]") : null;
  if (!(link instanceof HTMLAnchorElement)) return null;
  const { origin, pathname, search } = new URL(link.href, window.location.href);
  if (origin !== window.location.origin || !pathname.startsWith("/api/")) return null;
  if (link.target !== "_blank" && !link.hasAttribute("download")) return null;
  return { href: pathname + search, name: link.download };
}

// Файл, который собрал сервер, уходит в загрузки браузера под своим именем.
export function saveFile(blob: Blob, name: string): void {
  if (shower) {
    shower({ blob, name });
    return;
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
