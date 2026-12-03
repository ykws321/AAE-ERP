import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Archive, ArchiveRestore, Download, FileText, Search, Upload, X } from "lucide-react";
import { getJson, postJson, upload } from "../api";
import { useViews } from "../nav";
import type { Me } from "../api";
import { problemText, useDebounced, useList } from "../hooks";
import { KIND_ICONS, LIBRARY_KINDS as KINDS, validLine } from "../library";
import { t } from "../strings";
import type { LibraryFile, LibraryPage, Product, ProductPage } from "../types";
import { Empty, ErrorLine, Modal, PageTitle, TextField } from "../ui";

const API = "/api/v1/library";
const l = t.library;

// Карточка файла базы: название, вид, заметка, срок, товары, архив.
function FileEditor(props: {
  file: LibraryFile;
  canEdit: boolean;
  onClose: (changed: boolean) => void;
}) {
  const { file } = props;
  const [title, setTitle] = useState(file.title);
  const [kind, setKind] = useState(file.kind);
  const [note, setNote] = useState(file.note);
  const [valid, setValid] = useState(file.valid_until ?? "");
  const [products, setProducts] = useState(file.products);
  const [query, setQuery] = useState("");
  const wanted = useDebounced(query.trim());
  const [found, setFound] = useState<Product[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    if (!wanted) return;
    getJson<ProductPage>("/api/v1/products", { q: wanted, limit: 8 })
      .then((page) => active && setFound(page.items))
      .catch(() => active && setFound([]));
    return () => {
      active = false;
    };
  }, [wanted]);

  async function run(work: () => Promise<unknown>) {
    setBusy(true);
    try {
      await work();
      props.onClose(true);
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  function save(event: FormEvent) {
    event.preventDefault();
    void run(() =>
      postJson(`${API}/${file.id}`, {
        title,
        kind,
        note,
        valid_until: valid || null,
        product_ids: products.map((row) => row.id),
      }),
    );
  }

  function toggleArchive() {
    if (!file.archived && !window.confirm(l.archiveAsk)) return;
    void run(() => postJson(`${API}/${file.id}/archive`, { archived: !file.archived }));
  }

  const picked = new Set(products.map((row) => row.id));
  return (
    <Modal title={l.edit} onClose={() => props.onClose(false)} wide>
      <form className="form" onSubmit={save}>
        <p className="form-hint num">
          {file.name} · {t.chat.size(file.size)} · {l.sent(file.sent)}
        </p>
        <p className="form-hint num">{l.text(file.text_state, file.text_chars)}</p>
        <fieldset className="plain" disabled={!props.canEdit}>
          <div className="pair">
            <TextField label={l.title} value={title} onChange={setTitle} required />
            <label className="field">
              {l.kind}
              <select value={kind} onChange={(event) => setKind(event.target.value)}>
                {KINDS.map((key) => (
                  <option key={key} value={key}>
                    {t.libraryKinds[key]}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="pair">
            <label className="field">
              {l.validUntil}
              <input type="date" value={valid} onChange={(event) => setValid(event.target.value)} />
              <span className="form-hint">{l.validHint}</span>
            </label>
            <TextField label={l.note} value={note} onChange={setNote} />
          </div>
          <div className="file-products">
            <b>{l.products}</b>
            {products.length > 0 && (
              <ul className="chips">
                {products.map((row) => (
                  <li key={row.id}>
                    {row.name}
                    {props.canEdit && (
                      <button
                        type="button"
                        aria-label={`${l.removeProduct}: ${row.name}`}
                        title={l.removeProduct}
                        onClick={() => setProducts(products.filter((item) => item.id !== row.id))}
                      >
                        <X aria-hidden="true" />
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
            {props.canEdit && (
              <>
                <label className="search">
                  <Search aria-hidden="true" />
                  <input
                    type="search"
                    value={query}
                    placeholder={l.productSearch}
                    aria-label={l.productSearch}
                    onChange={(event) => setQuery(event.target.value)}
                  />
                </label>
                {wanted && (
                  <div className="product-picks">
                    {found
                      .filter((row) => !picked.has(row.id))
                      .map((row) => (
                        <button
                          key={row.id}
                          className="ghost compact"
                          type="button"
                          onClick={() => {
                            setProducts([...products, { id: row.id, name: row.name }]);
                            setQuery("");
                          }}
                        >
                          {row.name}
                        </button>
                      ))}
                  </div>
                )}
              </>
            )}
          </div>
        </fieldset>
        {error && (
          <p className="form-hint msg-problem" role="alert">
            {error}
          </p>
        )}
        <div className="actions">
          <a className="ghost" href={`${API}/${file.id}/file`} download>
            <Download aria-hidden="true" />
            {l.download}
          </a>
          {props.canEdit && (
            <button
              className="ghost with-icon"
              type="button"
              disabled={busy}
              onClick={toggleArchive}
            >
              {file.archived ? (
                <ArchiveRestore aria-hidden="true" />
              ) : (
                <Archive aria-hidden="true" />
              )}
              {file.archived ? l.fromArchive : l.toArchive}
            </button>
          )}
          {props.canEdit && (
            <button className="primary" type="submit" disabled={busy || !title.trim()}>
              {l.save}
            </button>
          )}
        </div>
      </form>
    </Modal>
  );
}

// Раздел «Документы»: база файлов CRM (S30). Загружают и правят каталог и технолог.
export default function Documents({ me }: { me: Me }) {
  const canEdit = me.actions.includes("library.edit");
  const [text, setText] = useState("");
  const query = useDebounced(text.trim());
  const [kind, setKind] = useState("");
  const [archived, setArchived] = useState(false);
  const pick = useCallback((key: string) => setArchived(key === "archive"), []);
  useViews(
    [
      { key: "active", label: l.active },
      { key: "archive", label: l.archive },
    ],
    archived ? "archive" : "active",
    pick,
  );
  const [newKind, setNewKind] = useState("other");
  const [open, setOpen] = useState<LibraryFile | null>(null);
  const [notice, setNotice] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const list = useList<LibraryFile, LibraryPage>(
    (offset) => getJson<LibraryPage>(API, { q: query, kind, archived: String(archived), offset }),
    `${query}|${kind}|${archived}`,
  );
  const total = list.data?.total ?? 0;

  async function add(files: File[]) {
    setBusy(true);
    const lines: string[] = [];
    let done = 0;
    for (const file of files) {
      try {
        await upload(API, file, { kind: newKind });
        done += 1;
      } catch (problem) {
        lines.push(l.failed(file.name, problemText(problem)));
      }
    }
    setNotice([l.uploaded(done), ...lines]);
    setBusy(false);
    list.reload();
  }

  return (
    <>
      <div className="section-head">
        <PageTitle />
      </div>
      <p className="muted">{l.hint}</p>
      <div className="toolbar">
        <label className="search">
          <Search aria-hidden="true" />
          <input
            type="search"
            value={text}
            placeholder={l.search}
            aria-label={t.search}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        <select value={kind} aria-label={l.kind} onChange={(event) => setKind(event.target.value)}>
          <option value="">{l.allKinds}</option>
          {KINDS.map((key) => (
            <option key={key} value={key}>
              {t.libraryKinds[key]}
            </option>
          ))}
        </select>
        {list.data && <span className="count num">{l.count(total)}</span>}
      </div>
      {canEdit && !archived && (
        <div className="toolbar library-upload">
          <select
            value={newKind}
            aria-label={l.uploadKind}
            title={l.uploadKind}
            onChange={(event) => setNewKind(event.target.value)}
          >
            {KINDS.map((key) => (
              <option key={key} value={key}>
                {t.libraryKinds[key]}
              </option>
            ))}
          </select>
          <button
            className="primary with-icon"
            type="button"
            disabled={busy}
            onClick={() => picker.current?.click()}
          >
            <Upload aria-hidden="true" />
            {busy ? t.loading : l.upload}
          </button>
          <input
            ref={picker}
            type="file"
            hidden
            multiple
            accept=".pdf,.doc,.docx,.xls,.xlsx,.csv,.txt,.jpg,.jpeg,.png,.webp,.mp4,.mp3,.ogg,.m4a"
            onChange={(event) => {
              void add(Array.from(event.target.files ?? []));
              event.target.value = "";
            }}
          />
        </div>
      )}
      {notice.length > 0 && (
        <div className="library-notice" role="status">
          {notice.map((line) => (
            <p key={line}>{line}</p>
          ))}
        </div>
      )}
      {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
      {list.data && total === 0 && !query && !kind && <Empty title={l.empty} />}
      {list.data && total === 0 && (query || kind) && <Empty title={l.nothing} />}
      {list.items.length > 0 && (
        <ul className="file-list" aria-busy={list.busy}>
          {list.items.map((file) => {
            const Icon = KIND_ICONS[file.kind] ?? FileText;
            return (
              <li key={file.id}>
                <button type="button" className="file-row" onClick={() => setOpen(file)}>
                  <Icon aria-hidden="true" />
                  <span className="file-main">
                    <b>{file.title}</b>
                    <small>
                      {[
                        t.libraryKinds[file.kind],
                        file.products.map((row) => row.name).join(", "),
                        file.note,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </small>
                  </span>
                  <span className="file-side num">
                    {file.valid_until && (
                      <span className={file.expired ? "badge bad" : "badge"}>
                        {validLine(file)}
                      </span>
                    )}
                    <small>
                      {t.chat.size(file.size)} · {l.sent(file.sent)}
                    </small>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {list.items.length < total && (
        <button className="ghost more" type="button" disabled={list.busy} onClick={list.more}>
          {list.busy ? t.loading : t.more}
        </button>
      )}
      {!list.data && !list.error && <p className="muted">{t.loading}</p>}
      {open && (
        <FileEditor
          file={open}
          canEdit={canEdit}
          onClose={(changed) => {
            setOpen(null);
            if (changed) list.reload();
          }}
        />
      )}
    </>
  );
}
