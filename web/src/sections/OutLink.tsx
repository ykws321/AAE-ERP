import type { ReactNode } from "react";

// Ссылка наружу: сайт и карта — в новой вкладке, почта и звонок — в своей программе. Адреса нет
// или он негодный — просто текст.
export default function OutLink({ href, children }: { href: string; children: ReactNode }) {
  if (!href) return <>{children}</>;
  const web = href.startsWith("http");
  return (
    <a
      className="link"
      href={href}
      target={web ? "_blank" : undefined}
      rel={web ? "noopener noreferrer" : undefined}
    >
      {children}
    </a>
  );
}
