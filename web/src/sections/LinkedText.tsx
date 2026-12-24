import { Fragment } from "react";
import { splitLinks } from "../links";

// Текст, в котором адрес сайта — ссылка: каталог, место на карте и счёт открывают нажатием,
// а не переписывают по буквам (T77).
export default function LinkedText({ text }: { text: string }) {
  return splitLinks(text).map((part, index) =>
    part.href ? (
      <a key={index} className="link" href={part.href} target="_blank" rel="noopener noreferrer">
        {part.text}
      </a>
    ) : (
      <Fragment key={index}>{part.text}</Fragment>
    ),
  );
}
