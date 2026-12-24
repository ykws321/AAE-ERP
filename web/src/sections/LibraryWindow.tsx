import { askFirst } from "../ask";
import { DOT, quoted } from "../format";
import { useEffect, useState } from "react";
import { FileText, Search } from "lucide-react";
import { getJson } from "../api";
import { MAX_FILES } from "../compose";
import { problemText, useAgain, useDebounced } from "../hooks";
import { t } from "../strings";
import type { LibraryFile, LibraryPage } from "../types";
import { KIND_ICONS, LIBRARY_KINDS as KINDS, validLine } from "../library";
import { Modal, Reading, SectionLink } from "../ui";

const API = "/api/v1/chat/library";

// «+» → Из базы файлов (S30): до 10 файлов базы. Копии файлов уходят в диалог через очередь.
export default function LibraryWindow(props: {
  onSend: (files: LibraryFile[]) => void;
  onClose: () => void;
}) {
  const [text, setText] = useState("");
  const query = useDebounced(text.trim());
  const [kind, setKind] = useState("");
  const [page, setPage] = useState<LibraryPage | null>(null);
  // Пустая выдача поиска — не пустая библиотека: слова о ней другие.
  const [sifted, setSifted] = useState(false);
  const [picked, setPicked] = useState<LibraryFile[]>([]);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

  useEffect(() => {
    let active = true;
    getJson<LibraryPage>(API, { q: query, kind })
      .then((data) => {
        if (!active) return;
        setPage(data);
        setSifted(Boolean(query || kind));
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [query, kind, again]);

  function toggle(file: LibraryFile) {
    if (picked.some((row) => row.id === file.id)) {
      setPicked(picked.filter((row) => row.id !== file.id));
    } else if (picked.length < MAX_FILES) {
      setPicked([...picked, file]);
    }
  }

  async function send() {
    const old = picked.filter((file) => file.expired).map((file) => quoted(file.title));
    if (old.length > 0 && !(await askFirst(t.chat.expiredAsk(old.join(", "))))) return;
    props.onSend(picked);
  }

  const rows = [
    ...picked,
    ...(page?.items ?? []).filter((row) => !picked.some((item) => item.id === row.id)),
  ];
  return (
    <Modal title={t.chat.libraryTitle} onClose={props.onClose} wide>
      <div className="form">
        <p className="form-hint">{t.chat.libraryHint}</p>
        <div className="toolbar price-tools">
          <label className="search">
            <Search aria-hidden="true" />
            <input
              type="search"
              value={text}
              placeholder={t.chat.librarySearch}
              aria-label={t.search}
              onChange={(event) => setText(event.target.value)}
            />
          </label>
          <select
            value={kind}
            aria-label={t.library.kind}
            onChange={(event) => setKind(event.target.value)}
          >
            <option value="">{t.chat.libraryAll}</option>
            {KINDS.map((key) => (
              <option key={key} value={key}>
                {t.libraryKinds[key]}
              </option>
            ))}
          </select>
        </div>
        {(error || !page) && <Reading error={error} onRetry={retry} />}
        {page?.items.length === 0 && sifted && <p className="muted">{t.library.nothing}</p>}
        {page?.items.length === 0 && !sifted && (
          <p className="muted">
            {t.chat.libraryEmpty} <SectionLink section="documents" name={t.menuShort.documents} />
          </p>
        )}
        <fieldset className="checks price-list" aria-label={t.chat.libraryTitle}>
          {rows.map((file) => {
            const Icon = KIND_ICONS[file.kind] ?? FileText;
            const checked = picked.some((row) => row.id === file.id);
            return (
              <label key={file.id}>
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={!checked && picked.length >= MAX_FILES}
                  onChange={() => toggle(file)}
                />
                <Icon className="library-icon" aria-hidden="true" />
                <span className="price-name">
                  {file.title}
                  <small>
                    {[
                      t.libraryKinds[file.kind],
                      t.chat.size(file.size),
                      t.shortList(file.products.map((row) => row.name)),
                    ]
                      .filter(Boolean)
                      .join(DOT)}
                    {file.valid_until && (
                      <>
                        {DOT}
                        <span className={file.expired ? "late-line" : undefined}>
                          {validLine(file)}
                        </span>
                      </>
                    )}
                  </small>
                </span>
                {/* Название не говорит, та ли это партия: файл видно до отправки. */}
                <a
                  className="link"
                  href={`${API}/${file.id}/file`}
                  target="_blank"
                  rel="noreferrer"
                >
                  {t.chat.libraryOpen}
                </a>
              </label>
            );
          })}
        </fieldset>
        <div className="actions">
          <button className="ghost" type="button" onClick={props.onClose}>
            {t.chat.cancel}
          </button>
          <button
            className="primary"
            type="button"
            disabled={picked.length === 0}
            onClick={() => void send()}
          >
            {t.chat.librarySend(picked.length)}
          </button>
        </div>
      </div>
    </Modal>
  );
}
