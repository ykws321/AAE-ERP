// Хранилище браузера: в частном режиме или при запрете его может не быть.
export function browserStore(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}
