import { describe, expect, it } from "vitest";
import {
  canDeleteForAll,
  canEdit,
  canForward,
  canReply,
  chooseHint,
  DELETE_MS,
  EDIT_MS,
  inWhatsApp,
  joinTexts,
  opensUp,
  plainText,
  toggleId,
} from "./messages";
import type { ChatMessage } from "./types";

const NOW = Date.parse("2026-12-01T10:00:00Z");

function message(fields: Partial<ChatMessage> = {}): ChatMessage {
  return {
    id: 1,
    direction: "out",
    origin: "system",
    kind: "text",
    subject: "",
    text: "Добрый день",
    status: "sent",
    author: "Тимур",
    sent_at: new Date(NOW - 60_000).toISOString(),
    media: null,
    media_error: false,
    transcript: "",
    transcript_error: "",
    transcribing: false,
    fail: "",
    due_at: null,
    held: false,
    call_state: "",
    call_video: false,
    quote: null,
    reactions: {},
    edited: false,
    original_text: "",
    deleted: "",
    pinned: false,
    starred: false,
    forwarded: false,
    contacts: [],
    library_id: null,
    ...fields,
  };
}

const ago = (ms: number) => new Date(NOW - ms).toISOString();
const FILE = { url: "/f", mime: "image/png", name: "a.png", size: 1 };

describe("сообщение в WhatsApp", () => {
  it("входящее и ушедшее — да; очередь, ошибка и звонок — нет", () => {
    expect(inWhatsApp(message({ direction: "in", status: "received" }))).toBe(true);
    for (const status of ["sent", "delivered", "read"]) {
      expect(inWhatsApp(message({ status }))).toBe(true);
    }
    for (const status of ["queued", "pending", "failed", "unsure"]) {
      expect(inWhatsApp(message({ status }))).toBe(false);
      expect(canReply(message({ status }))).toBe(false);
    }
    expect(inWhatsApp(message({ direction: "in", kind: "call" }))).toBe(false);
  });
});

describe("правка и удаление у всех", () => {
  it("правка: свой текст, 15 минут, не удалён", () => {
    expect(canEdit(message(), NOW)).toBe(true);
    expect(canEdit(message({ sent_at: ago(EDIT_MS) }), NOW)).toBe(true);
    expect(canEdit(message({ sent_at: ago(EDIT_MS + 1) }), NOW)).toBe(false);
    expect(canEdit(message({ direction: "in", status: "received" }), NOW)).toBe(false);
    expect(canEdit(message({ kind: "image", media: FILE }), NOW)).toBe(false);
    expect(canEdit(message({ deleted: "company" }), NOW)).toBe(false);
    expect(canEdit(message({ status: "queued" }), NOW)).toBe(false);
  });

  it("удаление у всех: своё сообщение, 2 дня", () => {
    expect(canDeleteForAll(message({ kind: "voice", media: FILE }), NOW)).toBe(true);
    expect(canDeleteForAll(message({ sent_at: ago(DELETE_MS + 1) }), NOW)).toBe(false);
    expect(canDeleteForAll(message({ direction: "in", status: "received" }), NOW)).toBe(false);
    expect(canDeleteForAll(message({ deleted: "client" }), NOW)).toBe(false);
    expect(canDeleteForAll(message({ status: "failed" }), NOW)).toBe(false);
  });
});

describe("пересылка и текст", () => {
  it("пересылка: текст или файл; звонок, удалённое и потерянный файл — нет", () => {
    expect(canForward(message())).toBe(true);
    expect(canForward(message({ kind: "image", text: "", media: FILE }))).toBe(true);
    expect(canForward(message({ kind: "image", text: "Подпись", media: null }))).toBe(false);
    expect(canForward(message({ kind: "call", text: "" }))).toBe(false);
    expect(canForward(message({ deleted: "company" }))).toBe(false);
    expect(canForward(message({ kind: "other", text: "" }))).toBe(false);
  });

  it("текст сообщения: текст или расшифровка; выбранные — строками по времени", () => {
    expect(plainText(message({ text: " Цена? " }))).toBe("Цена?");
    expect(plainText(message({ kind: "voice", text: "", transcript: "Привезите" }))).toBe(
      "Привезите",
    );
    const rows = [
      message({ id: 3, text: "третье", sent_at: ago(1000) }),
      message({ id: 1, text: "первое", sent_at: ago(3000) }),
      message({ id: 2, kind: "image", text: "", media: FILE, sent_at: ago(2000) }),
    ];
    expect(joinTexts(rows)).toBe("первое\nтретье");
  });

  it("контакт: пересылка 1 контакта с телефоном, текст — имя и телефон", () => {
    const card = { name: "Иван", phone: "+77017654321", company: "" };
    const contact = message({ kind: "contact", text: "", contacts: [card] });
    expect(canForward(contact)).toBe(true);
    expect(plainText(contact)).toBe("Иван +77017654321");
    expect(canForward(message({ kind: "contact", text: "", contacts: [card, card] }))).toBe(false);
    const noPhone = message({ kind: "contact", text: "", contacts: [{ ...card, phone: "" }] });
    expect(canForward(noPhone)).toBe(false);
    expect(plainText(noPhone)).toBe("Иван");
  });

  it("«Выберите диалог» — только когда есть из чего выбрать", () => {
    expect(chooseHint([{}])).toBe("Выберите диалог из списка.");
    expect(chooseHint([])).toBe("");
    expect(chooseHint(null)).toBe("");
  });

  it("выбор сообщения: повторное нажатие снимает выбор", () => {
    expect(toggleId([], 5)).toEqual([5]);
    expect(toggleId([5, 7], 5)).toEqual([7]);
  });

  it("меню открывается вверх только внизу экрана", () => {
    expect(opensUp(700, 800)).toBe(true);
    expect(opensUp(200, 800)).toBe(false);
    expect(opensUp(300, 500)).toBe(false); // сверху тоже мало места: меню идёт вниз
  });
});
