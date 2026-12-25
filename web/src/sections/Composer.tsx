import { useEffect, useRef, useState } from "react";
import type { ClipboardEvent, FormEvent, KeyboardEvent } from "react";
import {
  BookOpen,
  Check,
  Contact,
  FileText,
  Library,
  Image as ImageIcon,
  Mic,
  Music,
  Paperclip,
  Pause,
  Pencil,
  Play,
  Plus,
  Reply,
  Send,
  Smile,
  Tags,
  Trash2,
  Video,
  X,
} from "lucide-react";
import { postJson, upload } from "../api";
import {
  addFiles,
  attachFault,
  canAttach,
  EMOJI,
  fileGroup,
  insertAt,
  insertBlock,
  INSTAGRAM_MAX_TEXT,
  MAX_TEXT,
  textLimit,
  PICKS,
} from "../compose";
import { useDropPlace } from "../drop";
import { useGrowing, useMedia } from "../hooks";
import { useMenuKeys } from "../menuKeys";
import { useLeave } from "../motion";
import { errorText, t } from "../strings";
import { canRecord, clockText, fixDuration, LIVE_BARS, useRecorder, voiceFileName } from "../voice";
import type { Recorded } from "../voice";
import { draftFiles, draftText, keepDraft } from "../typed";
import type { LibraryFile } from "../types";
import ContactWindow from "./ContactWindow";
import LibraryWindow from "./LibraryWindow";
import PriceListWindow from "./PriceListWindow";
import PriceWindow from "./PriceWindow";

const API = "/api/v1/chat";
const FILE_ICONS = { image: ImageIcon, video: Video, audio: Music, doc: FileText };
type Pick = keyof typeof PICKS;

// Строка сообщения как в WhatsApp (S29): «+» с видами вложений, эмодзи, поле-пилюля,
// микрофон или «Отправить». Запись: корзина, точка и время, живая волна, пауза, отправка.
// Ответ на сообщение: полоса цитаты над строкой. Правка: полоса «Изменение» и «Сохранить».
export default function Composer(props: {
  dialogId: number;
  text: string;
  setText: (text: string) => void;
  blocked: boolean;
  busy: boolean;
  act: (run: () => Promise<unknown>) => void;
  onError: (text: string) => void;
  reply: { id: number; who: string; line: string } | null;
  onCancelReply: () => void;
  editing: { id: number; line: string } | null;
  onCancelEdit: () => void;
  // Раздел «Товары» есть у роли: «+» показывает «Каталог и прайс».
  canPrice: boolean;
  // Есть раздел «Прайс» и право отправки: «+» показывает «Прайс-лист файлом».
  canPriceList: boolean;
  // Ящик почты (S25): нет голосовых и карточек контакта.
  mail?: boolean;
  // Instagram (S71, D-123): только текст до 1000 знаков, без файлов и голосовых.
  textOnly?: boolean;
}) {
  const { dialogId, text, setText, act, reply, editing } = props;
  const filesOk = !props.textOnly;
  const maxText = props.textOnly ? INSTAGRAM_MAX_TEXT : MAX_TEXT;
  const [files, setFiles] = useState(() => draftFiles(dialogId));
  // Файлы в пути. Их не убрать: крестик снимал файл с экрана, а клиент его всё равно получал.
  const [going, setGoing] = useState<File[]>([]);
  const [voice, setVoice] = useState<Recorded | null>(null);
  const [menu, setMenu] = useState<"" | "plus" | "emoji">("");
  const [win, setWin] = useState<"" | "contact" | "price" | "library" | "pricelist">("");
  const field = useRef<HTMLTextAreaElement>(null);
  useGrowing(field);
  // Меню «+» и смайлы уходят анимацией (D-150).
  const plusBox = useRef<HTMLDivElement>(null);
  const emojiBox = useRef<HTMLDivElement>(null);
  useLeave(plusBox, menu === "plus");
  useLeave(emojiBox, menu === "emoji");
  const pickers = useRef<Record<Pick, HTMLInputElement | null>>({
    doc: null,
    media: null,
    audio: null,
  });
  // «Отправить» во время записи: запись встаёт и сразу уходит.
  const sendOnStop = useRef(false);
  const recorder = useRecorder(
    (recorded) => {
      if (sendOnStop.current) {
        sendOnStop.current = false;
        void sendVoice(recorded);
      } else setVoice(recorded); // 3 минуты прошли: запись ждёт отправки
    },
    (problem) => props.onError(t.chat.mic[problem]),
  );
  const recording = recorder.seconds !== null;

  // Ответ или правка: курсор встаёт в поле ввода.
  const target = reply?.id ?? editing?.id ?? 0;
  useEffect(() => {
    if (target) field.current?.focus();
  }, [target]);

  // Ответ на первое сообщение отправки: поле формы для файла и голосового.
  const replyField = (): Record<string, string> => (reply ? { reply_to: String(reply.id) } : {});

  const plusButton = useRef<HTMLButtonElement>(null);
  const smileButton = useRef<HTMLButtonElement>(null);
  useMenuKeys(
    plusBox,
    () => plusButton.current,
    () => setMenu(""),
    menu === "plus",
  );
  useMenuKeys(
    emojiBox,
    () => smileButton.current,
    () => setMenu(""),
    menu === "emoji",
  );

  function putFiles(rows: File[]) {
    setFiles(rows);
    keepDraft(dialogId, { files: rows });
  }

  function dropVoice() {
    if (voice) URL.revokeObjectURL(voice.url);
    setVoice(null);
  }

  function sendVoice(recorded: Recorded) {
    act(async () => {
      const record = new File([recorded.blob], voiceFileName(recorded.type), {
        type: recorded.type,
      });
      try {
        await upload(`${API}/dialogs/${dialogId}/send-voice`, record, replyField());
        props.onCancelReply();
      } finally {
        URL.revokeObjectURL(recorded.url);
      }
    });
  }

  function send(event?: FormEvent) {
    event?.preventDefault();
    if (props.busy) return;
    if (limit.over > 0) return;
    if (editing) {
      const changed = text;
      if (!changed.trim()) return;
      act(async () => {
        await postJson(`${API}/messages/${editing.id}/edit`, { text: changed });
        props.onCancelEdit();
      });
      return;
    }
    if (props.blocked) return;
    if (recording) {
      sendOnStop.current = true;
      recorder.stop();
      return;
    }
    if (voice) {
      const ready = voice;
      setVoice(null);
      sendVoice(ready);
      return;
    }
    if (!text.trim() && files.length === 0) return;
    const queue = files;
    const caption = text;
    const quote = replyField();
    act(async () => {
      // Ответ уже в пути: ушли в другой диалог и вернулись — его не отправят 2-й раз (D-210).
      let left = { text: caption, files: queue };
      keepDraft(dialogId, { text: "", files: [] });
      try {
        // Файлы уходят по очереди. Подпись и цитата идут с первым файлом, как в WhatsApp.
        for (const [index, file] of queue.entries()) {
          setGoing(queue.slice(index));
          await upload(`${API}/dialogs/${dialogId}/send-file`, file, {
            caption: index === 0 ? caption : "",
            ...(index === 0 ? quote : {}),
          });
          if (index === 0) takeOut(caption);
          left = { text: "", files: left.files.filter((row) => row !== file) };
          setFiles((rows) => rows.filter((row) => row !== file));
        }
        if (queue.length === 0) {
          await postJson(`${API}/dialogs/${dialogId}/send`, {
            text: caption,
            reply_to: reply?.id ?? null,
          });
          takeOut(caption);
        }
      } catch (problem) {
        // Выбранное, пока отправка шла, стоит после того, что не ушло.
        const added = draftFiles(dialogId).filter((row) => !queue.includes(row));
        keepDraft(dialogId, {
          text: draftText(dialogId) || left.text,
          files: [...left.files, ...added],
        });
        throw problem;
      } finally {
        setGoing([]);
      }
      const added = draftFiles(dialogId).filter((row) => !queue.includes(row));
      keepDraft(dialogId, { files: added });
      props.onCancelReply();
    });
  }

  // Ответ ушёл: поле теряет только его. Набранное, пока он шёл, остаётся: на медленной связи
  // человек пишет следующее сообщение сразу, и оно стиралось вместе с отправленным (T62).
  function takeOut(sent: string) {
    const now = draftText(dialogId);
    setText(now.startsWith(sent) ? now.slice(sent.length).trimStart() : now);
  }

  function attach(list: File[]) {
    const good = list.filter((file) => canAttach(file.name));
    const result = addFiles(files, good);
    putFiles(result.files);
    const names = list.map((file) => file.name);
    if (good.length < list.length) props.onError(errorText(attachFault(names)));
    else props.onError(result.dropped ? t.chat.filesDropped(result.dropped) : "");
  }

  // Снимок экрана или файл из буфера встаёт к ответу, как в WhatsApp. Ячейки Excel кладут в буфер и
  // текст, и картинку: берём текст.
  function onPaste(event: ClipboardEvent) {
    const list = Array.from(event.clipboardData.files);
    if (!list.length || !filesOk || event.clipboardData.getData("text/plain")) return;
    event.preventDefault();
    attach(list);
  }

  // Файл бросают в открытый диалог. Во время записи и правки места для файла нет.
  const form = useRef<HTMLFormElement>(null);
  const takesFiles = filesOk && !editing && !recording && !voice && !props.blocked;
  const over = useDropPlace(form, ".chat-feed", takesFiles, attach);

  function addEmoji(piece: string) {
    const box = field.current;
    const next = insertAt(
      text,
      box?.selectionStart ?? text.length,
      box?.selectionEnd ?? text.length,
      piece,
    );
    setText(next.text);
    window.requestAnimationFrame(() => {
      box?.focus();
      box?.setSelectionRange(next.caret, next.caret);
    });
  }

  // Файлы базы уходят по очереди. Подпись и цитата идут с первым файлом, как у своих файлов.
  function sendLibrary(files: LibraryFile[]) {
    setWin("");
    const caption = text;
    const quote = reply?.id ?? null;
    act(async () => {
      for (const [index, file] of files.entries()) {
        await postJson(`${API}/dialogs/${dialogId}/send-library`, {
          file_id: file.id,
          caption: index === 0 ? caption : "",
          reply_to: index === 0 ? quote : null,
        });
        if (index === 0) takeOut(caption);
      }
      props.onCancelReply();
    });
  }

  // Строки прайса встают на место курсора отдельным абзацем.
  function addBlock(block: string) {
    const box = field.current;
    const next = insertBlock(
      text,
      box?.selectionStart ?? text.length,
      box?.selectionEnd ?? text.length,
      block,
    );
    setText(next.text);
    setWin("");
    window.requestAnimationFrame(() => {
      box?.focus();
      box?.setSelectionRange(next.caret, next.caret);
    });
  }

  // На телефоне Enter — новая строка, как в WhatsApp: Shift там нет, и полслова уходило клиенту.
  const touch = useMedia("(hover: none) and (pointer: coarse)");
  function onKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !touch) {
      event.preventDefault();
      send();
    } else if (event.key === "Escape" && (reply || editing)) {
      event.preventDefault();
      if (editing) props.onCancelEdit();
      else props.onCancelReply();
    }
  }

  const hasContent = Boolean(text.trim()) || files.length > 0 || Boolean(voice);
  const limit = textLimit(text.length, maxText);
  const waves = [
    ...new Array<number>(LIVE_BARS - recorder.levels.length).fill(0),
    ...recorder.levels,
  ];
  // Окна «Контакт» и «Каталог и прайс» стоят рядом со строкой, а не внутри её формы:
  // форма в форме отправляет страницу браузером мимо React.
  const windows = (
    <>
      {win === "contact" && (
        <ContactWindow
          dialogId={dialogId}
          onClose={(sent) => {
            setWin("");
            if (sent) act(async () => undefined); // лента читает новое сообщение
          }}
        />
      )}
      {win === "price" && (
        <PriceWindow dialogId={dialogId} onInsert={addBlock} onClose={() => setWin("")} />
      )}
      {win === "library" && <LibraryWindow onSend={sendLibrary} onClose={() => setWin("")} />}
      {win === "pricelist" && (
        <PriceListWindow
          dialogId={dialogId}
          onClose={(sent) => {
            setWin("");
            if (sent) act(async () => undefined); // лента читает новое сообщение
          }}
        />
      )}
    </>
  );
  return (
    <>
      {windows}
      <form ref={form} className="composer" onSubmit={send}>
        {over && (
          <div className="chat-drop" role="status">
            <Paperclip aria-hidden="true" />
            {t.chat.dropHere}
          </div>
        )}
        {limit.show && (
          <div
            id="composer-limit"
            className={limit.over > 0 ? "composer-limit over" : "composer-limit"}
            role={limit.over > 0 ? "alert" : undefined}
          >
            {limit.over > 0 && (
              <span>{t.chat.textOver(Boolean(props.textOnly), maxText, limit.over)}</span>
            )}
            <span className="num">{t.chat.textCount(text.length, maxText)}</span>
          </div>
        )}
        {(reply || editing) && (
          <div className="composer-quote">
            {editing ? <Pencil aria-hidden="true" /> : <Reply aria-hidden="true" />}
            <span>
              <b>{editing ? t.chat.editing : t.chat.replyTo(reply?.who ?? "")}</b>
              <small>{editing ? editing.line : reply?.line}</small>
            </span>
            <button
              className="icon-button"
              type="button"
              aria-label={editing ? t.chat.cancelEdit : t.chat.cancelReply}
              title={editing ? t.chat.cancelEdit : t.chat.cancelReply}
              onClick={editing ? props.onCancelEdit : props.onCancelReply}
            >
              <X aria-hidden="true" />
            </button>
          </div>
        )}
        {files.length > 0 && (
          <ul className="composer-files">
            {files.map((file) => {
              const Icon = FILE_ICONS[fileGroup(file)];
              const sent = going.includes(file);
              return (
                <li key={`${file.name}|${file.size}|${file.lastModified}`}>
                  <Icon aria-hidden="true" />
                  <span>{file.name}</span>
                  <small className="num" role={file === going[0] ? "status" : undefined}>
                    {file === going[0] ? t.sendingFile(1, 1) : t.chat.size(file.size)}
                  </small>
                  <button
                    className="icon-button"
                    type="button"
                    disabled={sent}
                    aria-label={t.chat.removeFile}
                    title={sent ? undefined : t.chat.removeFile}
                    onClick={() => putFiles(files.filter((row) => row !== file))}
                  >
                    <X aria-hidden="true" />
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        {(Object.keys(PICKS) as Pick[]).map((pick) => (
          <input
            key={pick}
            ref={(element) => {
              pickers.current[pick] = element;
            }}
            type="file"
            hidden
            multiple
            accept={PICKS[pick]}
            onChange={(event) => {
              attach(Array.from(event.target.files ?? []));
              event.target.value = "";
            }}
          />
        ))}
        {menu === "plus" && (
          <div ref={plusBox} className="composer-menu" role="menu" aria-label={t.chat.attach}>
            {filesOk &&
              (
                [
                  ["doc", FileText, t.chat.pickDoc],
                  ["media", ImageIcon, t.chat.pickMedia],
                  ["audio", Music, t.chat.pickAudio],
                ] as const
              ).map(([pick, Icon, title]) => (
                <button
                  key={pick}
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMenu("");
                    pickers.current[pick]?.click();
                  }}
                >
                  <Icon aria-hidden="true" />
                  {title}
                </button>
              ))}
            {filesOk && (
              <button
                type="button"
                role="menuitem"
                disabled={props.blocked}
                onClick={() => {
                  setMenu("");
                  setWin("library");
                }}
              >
                <Library aria-hidden="true" />
                {t.chat.pickLibrary}
              </button>
            )}
            {!props.mail && !props.textOnly && (
              <button
                type="button"
                role="menuitem"
                disabled={props.blocked}
                onClick={() => {
                  setMenu("");
                  setWin("contact");
                }}
              >
                <Contact aria-hidden="true" />
                {t.chat.pickContact}
              </button>
            )}
            {props.canPrice && (
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setMenu("");
                  setWin("price");
                }}
              >
                <BookOpen aria-hidden="true" />
                {t.chat.pickPrice}
              </button>
            )}
            {props.canPriceList && filesOk && (
              <button
                type="button"
                role="menuitem"
                disabled={props.blocked}
                onClick={() => {
                  setMenu("");
                  setWin("pricelist");
                }}
              >
                <Tags aria-hidden="true" />
                {t.chat.pickPriceList}
              </button>
            )}
          </div>
        )}

        {menu === "emoji" && (
          <div ref={emojiBox} className="composer-emoji" role="menu" aria-label={t.chat.emoji}>
            {EMOJI.map((piece) => (
              <button
                key={piece}
                type="button"
                role="menuitem"
                aria-label={piece}
                onClick={() => addEmoji(piece)}
              >
                {piece}
              </button>
            ))}
          </div>
        )}
        {recording ? (
          <div className="composer-row recording">
            <button
              className="icon-button"
              type="button"
              aria-label={t.chat.dropRecord}
              title={t.chat.dropRecord}
              onClick={recorder.drop}
            >
              <Trash2 aria-hidden="true" />
            </button>
            <span className={recorder.paused ? "rec-dot paused" : "rec-dot"} aria-hidden="true" />
            <span className="num" role="timer" aria-label={t.chat.recordTime}>
              {clockText(recorder.seconds ?? 0)}
            </span>
            <span className="rec-wave" aria-hidden="true">
              {waves.map((level, index) => (
                <i key={index} style={{ height: `${Math.max(8, Math.round(level * 100))}%` }} />
              ))}
            </span>
            <button
              className="icon-button"
              type="button"
              aria-label={recorder.paused ? t.chat.resumeRecord : t.chat.pauseRecord}
              title={recorder.paused ? t.chat.resumeRecord : t.chat.pauseRecord}
              onClick={recorder.paused ? recorder.resume : recorder.pause}
            >
              {recorder.paused ? <Play aria-hidden="true" /> : <Pause aria-hidden="true" />}
            </button>
            <button
              className="composer-go"
              type="submit"
              aria-label={t.chat.sendVoice}
              title={t.chat.sendVoice}
              disabled={props.busy || props.blocked}
            >
              <Send aria-hidden="true" />
            </button>
          </div>
        ) : voice ? (
          <div className="composer-row">
            <button
              className="icon-button"
              type="button"
              aria-label={t.chat.dropRecord}
              title={t.chat.dropRecord}
              onClick={dropVoice}
            >
              <Trash2 aria-hidden="true" />
            </button>
            <audio
              controls
              preload="metadata"
              src={voice.url}
              aria-label={t.chat.voiceReady}
              onLoadedMetadata={(event) => fixDuration(event.currentTarget)}
            />
            <button
              className="composer-go"
              type="submit"
              aria-label={t.chat.sendVoice}
              title={t.chat.sendVoice}
              disabled={props.busy || props.blocked}
            >
              <Send aria-hidden="true" />
            </button>
          </div>
        ) : editing ? (
          <div className="composer-row">
            <div className="composer-pill">
              <textarea
                ref={field}
                rows={1}
                value={text}
                aria-label={t.chat.editing}
                onChange={(event) => setText(event.target.value)}
                onKeyDown={onKey}
              />
            </div>
            <button
              className="composer-go"
              type="submit"
              aria-label={t.chat.saveEdit}
              title={t.chat.saveEdit}
              disabled={props.busy || !text.trim() || limit.over > 0}
            >
              <Check aria-hidden="true" />
            </button>
          </div>
        ) : (
          <div className="composer-row">
            {(filesOk || props.canPrice) && (
              <button
                ref={plusButton}
                className="icon-button"
                type="button"
                aria-label={t.chat.attach}
                title={t.chat.attach}
                aria-expanded={menu === "plus"}
                onClick={() => setMenu(menu === "plus" ? "" : "plus")}
              >
                {menu === "plus" ? <X aria-hidden="true" /> : <Plus aria-hidden="true" />}
              </button>
            )}
            <div className="composer-pill">
              <button
                ref={smileButton}
                className="composer-smile"
                type="button"
                aria-label={t.chat.emoji}
                title={t.chat.emoji}
                aria-expanded={menu === "emoji"}
                onClick={() => setMenu(menu === "emoji" ? "" : "emoji")}
              >
                <Smile aria-hidden="true" />
              </button>
              <textarea
                ref={field}
                rows={1}
                value={text}
                aria-label={files.length > 0 ? t.chat.caption : t.chat.message}
                aria-describedby={limit.show ? "composer-limit" : undefined}
                placeholder={files.length > 0 ? t.chat.caption : t.chat.message}
                onChange={(event) => setText(event.target.value)}
                onKeyDown={onKey}
                onPaste={onPaste}
              />
              {files.length === 0 && filesOk && (
                <button
                  className="composer-clip"
                  type="button"
                  aria-label={t.chat.pickDoc}
                  title={t.chat.pickDoc}
                  onClick={() => pickers.current.doc?.click()}
                >
                  <Paperclip aria-hidden="true" />
                </button>
              )}
            </div>
            {hasContent || !canRecord() || props.mail || props.textOnly ? (
              <button
                className="composer-go"
                type="submit"
                aria-label={t.chat.send}
                title={t.chat.send}
                disabled={props.busy || !hasContent || props.blocked || limit.over > 0}
              >
                <Send aria-hidden="true" />
              </button>
            ) : (
              /* Микрофон браузер даёт только по HTTPS: по адресу http кнопки нет. */
              <button
                className="composer-go"
                type="button"
                aria-label={t.chat.record}
                title={t.chat.record}
                disabled={props.busy || props.blocked}
                onClick={() => {
                  props.onError("");
                  setMenu("");
                  void recorder.start();
                }}
              >
                <Mic aria-hidden="true" />
              </button>
            )}
          </div>
        )}
      </form>
    </>
  );
}
