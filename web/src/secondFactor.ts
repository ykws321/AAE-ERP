// Второй фактор (T12): вид ключа приложения кодов.

// Ключ группами по 4 знака: человек переписывает его без ошибки.
export function groupSecret(secret: string): string {
  return secret.replace(/(.{4})(?=.)/g, "$1 ");
}
