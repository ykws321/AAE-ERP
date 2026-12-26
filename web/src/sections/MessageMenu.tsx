import { useEffect, useRef, useState } from "react";
import {
  SquareCheck,
  Copy,
  Download,
  Forward,
  NotebookPen,
  Pencil,
  Pin,
  PinOff,
  Plus,
  Reply,
  Star,
  StarOff,
  Trash2,
} from "lucide-react";
import { now } from "../clock";
import { EMOJI, REACTIONS } from "../compose";
import { useMenuKeys } from "../menuKeys";
import { canDeleteForAll, canEdit, canForward, canReply, plainText } from "../messages";
import { useLeave } from "../motion";
import { t } from "../strings";
import type { ChatMessage } from "../types";

export type MenuAction =
  "reply" | "copy" | "forward" | "pin" | "star" | "edit" | "note" | "select" | "delete";

// Меню сообщения как в WhatsApp: реакции сверху, действия списком (S29).
// Пункт виден, только если сервер примет действие: сообщение в WhatsApp, срок не прошёл.
export default function MessageMenu(props: {
  message: ChatMessage;
  canSend: boolean;
  canNote: boolean;
  // Реакции, правка и удаление у всех есть только в WhatsApp. Почта (S25) и Instagram (S71) — нет.
  messenger?: boolean;
  up: boolean;
  onReact: (emoji: string) => void;
  onAction: (action: MenuAction) => void;
  onClose: () => void;
}) {
  const { message, canSend } = props;
  const [more, setMore] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const close = useRef(props.onClose);
  useLeave(box);
  // Сроки правки и удаления считаются от момента, когда человек открыл меню.
  const [opened] = useState(() => now().getTime());
  const mine = message.reactions.company ?? "";

  useEffect(() => {
    close.current = props.onClose;
  });

  useMenuKeys(
    box,
    () => box.current?.closest(".msg")?.querySelector<HTMLElement>(".msg-more"),
    props.onClose,
  );
  // Нажатие вне меню закрывает его. Лента обновляется каждые 5 секунд: обработчик ставится 1 раз.
  useEffect(() => {
    const onDown = (event: PointerEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) close.current();
    };
    window.addEventListener("pointerdown", onDown);
    return () => window.removeEventListener("pointerdown", onDown);
  }, []);

  const sendable = canSend && canReply(message);
  const messenger = props.messenger ?? true;
  const items: [MenuAction, typeof Reply, string, boolean][] = [
    ["reply", Reply, t.chat.reply, sendable],
    ["copy", Copy, t.chat.copy, Boolean(plainText(message))],
    ["forward", Forward, t.chat.forward, canForward(message)],
    [
      "pin",
      message.pinned ? PinOff : Pin,
      message.pinned ? t.chat.unpin : t.chat.pin,
      message.kind !== "call",
    ],
    ["star", message.starred ? StarOff : Star, message.starred ? t.chat.unstar : t.chat.star, true],
    ["edit", Pencil, t.chat.edit, messenger && canSend && canEdit(message, opened)],
    ["note", NotebookPen, t.chat.toNote, props.canNote && Boolean(plainText(message))],
    ["select", SquareCheck, t.chat.select, message.kind !== "call"],
    ["delete", Trash2, t.chat.deleteAll, messenger && canSend && canDeleteForAll(message, opened)],
  ];

  return (
    <div
      ref={box}
      className={`msg-menu${props.up ? " up" : ""}${message.direction === "out" ? " out" : ""}`}
      role="menu"
      aria-label={t.chat.actions}
    >
      {sendable && messenger && (
        <div className="msg-react" role="group" aria-label={t.chat.reactions}>
          {REACTIONS.map((emoji) => (
            <button
              key={emoji}
              type="button"
              role="menuitemradio"
              aria-checked={mine === emoji}
              aria-label={emoji}
              onClick={() => props.onReact(mine === emoji ? "" : emoji)}
            >
              {emoji}
            </button>
          ))}
          <button
            className="msg-react-more"
            type="button"
            role="menuitem"
            aria-label={t.chat.moreReactions}
            title={t.chat.moreReactions}
            aria-expanded={more}
            onClick={() => setMore(!more)}
          >
            <Plus aria-hidden="true" />
          </button>
        </div>
      )}
      {sendable && messenger && more && (
        <div className="msg-react-grid" role="group" aria-label={t.chat.moreReactions}>
          {EMOJI.map((emoji) => (
            <button
              key={emoji}
              type="button"
              role="menuitemradio"
              aria-checked={mine === emoji}
              aria-label={emoji}
              onClick={() => props.onReact(mine === emoji ? "" : emoji)}
            >
              {emoji}
            </button>
          ))}
        </div>
      )}
      {items
        .filter(([, , , shown]) => shown)
        .map(([action, Icon, title]) => (
          <button
            key={action}
            className={action === "delete" ? "danger" : undefined}
            type="button"
            role="menuitem"
            onClick={() => props.onAction(action)}
          >
            <Icon aria-hidden="true" />
            {title}
          </button>
        ))}
      {message.media && (
        <a
          role="menuitem"
          href={message.media.url}
          download={message.media.name || true}
          onClick={props.onClose}
        >
          <Download aria-hidden="true" />
          {t.chat.saveAs}
        </a>
      )}
    </div>
  );
}
