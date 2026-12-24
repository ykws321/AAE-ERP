import { splitLinks } from "../links";
import OutLink from "./OutLink";

// Текст, в котором адрес сайта, почта и телефон — ссылки: каталог, место на карте и номер
// открывают нажатием, а не переписывают по буквам (T77).
export default function LinkedText({ text }: { text: string }) {
  return splitLinks(text).map((part, index) => (
    <OutLink key={index} href={part.href}>
      {part.text}
    </OutLink>
  ));
}
