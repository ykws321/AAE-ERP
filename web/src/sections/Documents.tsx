import { askFirst } from "../ask";
import { DAY_FIRST, DAY_LAST, DOT, formatDate } from "../format";
import { useCallback, useContext, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  Archive,
  ArchiveRestore,
  Download,
  FileText,
  Replace,
  Search,
  Upload,
  X,
} from "lucide-react";
import { getJson, postJson, upload } from "../api";
import { Waits, useViews, useStartView } from "../nav";
import type { Me } from "../api";
import {
  PICK,
  pickProducts,
  filesMoved,
  problemText,
  useDayTurn,
  useDebounced,
  useList,
  useSearch,
} from "../hooks";
import {
  FILE_TYPES,
  KIND_ICONS,
  LIBRARY_KINDS as KINDS,
  needsProduct,
  productWords,
  validLine,
} from "../library";
import { opensInTab } from "../links";
import { useKept } from "../place";
import { t } from "../strings";
import { onlyChanged, same } from "../typed";
import type { LibraryFile, LibraryPage, ProductRef } from "../types";
import {
  ActionBar,
  Empty,
  ErrorLine,
  Flyout,
  Modal,
  MoreButton,
  NoteLine,
  SearchCut,
  SearchNote,
  SectionHead,
  TextField,
} from "../ui";
import QualityAsks from "./QualityAsks";

const API = "/api/v1/library";
const l = t.library;

// Размер, отправки и чтение текста: строки над карточкой файла. Фото видно сразу: имя «IMG_1007» не
// говорит, что это за товар (T62, круг 114). Текста в фото нет, и строки о нём тоже.
function FileLines({ file }: { file: LibraryFile }) {
  const [lost, setLost] = useState(false);
  const photo = file.mime.startsWith("image/");
  return (
    <>
      {photo && !lost && (
        <img
          className="file-photo"
          src={`${API}/${file.id}/file?view=1`}
          alt={file.title}
          onError={() => setLost(true)}
        />
      )}
      <p className="form-hint num">
        {file.name}
        {DOT}
        {t.chat.size(file.size)}
        {DOT}
        {l.sent(file.sent)}
      </p>
      {!photo && <p className="form-hint num">{l.text(file.text_state, file.text_chars)}</p>}
    </>
  );
}

const fileLink = (file: LibraryFile) => ({
  label: opensInTab(file.name) ? t.open : l.download,
  icon: opensInTab(file.name) ? FileText : Download,
  href: `${API}/${file.id}/file`,
  file: file.name,
});

// Карточка файла для чтения: роль без правки базы видит слова, не серые поля формы (T62).
function FileCard({ file, onClose }: { file: LibraryFile; onClose: () => void }) {
  return (
    <Modal title={file.title} onClose={onClose} wide>
      <div className="form">
        <FileLines file={file} />
        <dl className="fact-rows">
          <dt>{l.kind}</dt>
          <dd>{t.libraryKinds[file.kind] ?? file.kind}</dd>
          {file.valid_until && (
            <>
              <dt>{l.validUntil}</dt>
              <dd className="num">
                {file.expired ? (
                  <span className="badge bad">{validLine(file)}</span>
                ) : (
                  formatDate(file.valid_until)
                )}
              </dd>
            </>
          )}
          {file.note && (
            <>
              <dt>{l.note}</dt>
              <dd>{file.note}</dd>
            </>
          )}
        </dl>
        {file.products.length > 0 && (
          <div className="file-products">
            <b>{l.products}</b>
            <ul className="chips">
              {file.products.map((row) => (
                <li key={row.id}>{row.name}</li>
              ))}
            </ul>
          </div>
        )}
        <ActionBar busy={false} fault="" items={[fileLink(file)]} />
      </div>
    </Modal>
  );
}

// Правка файла базы: название, вид, заметка, срок, товары, архив.
// fresh — файл только что встал на место прежнего или закрыл просьбу: осталось внести его срок.
// more — файлы разбирают подряд: после записи откроется следующий.
function FileEditor(props: {
  file: LibraryFile;
  fresh: string;
  more: boolean;
  onClose: (changed: boolean) => void;
  onReplaced: (file: LibraryFile) => void;
}) {
  const { file } = props;
  const picker = useRef<HTMLInputElement>(null);
  const [title, setTitle] = useState(file.title);
  const [kind, setKind] = useState(file.kind);
  const [note, setNote] = useState(file.note);
  const [valid, setValid] = useState(file.valid_until ?? "");
  const [products, setProducts] = useState(file.products);
  const [query, setQuery] = useState(needsProduct(file) ? productWords(file.title) : "");
  const search = useSearch<ProductRef>(query, pickProducts);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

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

  const body = {
    title,
    kind,
    note,
    valid_until: valid || null,
    product_ids: products.map((row) => row.id),
  };
  const kept = {
    ...{ title: file.title, kind: file.kind, note: file.note },
    valid_until: file.valid_until ?? null,
    product_ids: file.products.map((row) => row.id),
  };

  // products_was — товары, которые видело окно: добавленный коллегой товар запись не уберёт (D-351).
  const changes = () => {
    const part = onlyChanged(body, kept);
    return part.product_ids ? { ...part, products_was: kept.product_ids } : part;
  };

  function take(row: ProductRef) {
    setProducts([...products, { id: row.id, name: row.name }]);
    setQuery("");
    // «IMG_1007» не говорит ничего: файл получает имя товара. Своё название не меняется.
    if (title === file.title && needsProduct(file) && !productWords(title)) setTitle(row.name);
  }

  function save(event: FormEvent) {
    event.preventDefault();
    void run(() => postJson(`${API}/${file.id}`, changes()));
  }

  async function toggleArchive() {
    if (!file.archived && !(await askFirst(l.archiveAsk))) return;
    // Правки карточки пишутся вместе с архивом, а не пропадают (D-210).
    void run(async () => {
      if (!same(body, kept)) await postJson(`${API}/${file.id}`, changes());
      await postJson(`${API}/${file.id}/archive`, { archived: !file.archived });
    });
  }

  async function replace(next: File) {
    setBusy(true);
    setError("");
    try {
      // Правки карточки переходят к новому файлу, а не пропадают (D-210).
      if (!same(body, kept)) await postJson(`${API}/${file.id}`, changes());
      props.onReplaced(await upload<LibraryFile>(`${API}/${file.id}/replace`, next));
    } catch (problem) {
      setError(problemText(problem));
    } finally {
      setBusy(false);
    }
  }

  const due = !file.archived && Boolean(file.expired || file.soon);
  const swap = { label: l.replace, icon: Replace, onPick: () => picker.current?.click() };
  const picked = new Set(products.map((row) => row.id));
  const offer = search.rows.filter((row) => !picked.has(row.id));
  return (
    <Modal title={l.edit} onClose={() => props.onClose(false)} wide unsaved={!same(body, kept)}>
      <form className="form" onSubmit={save}>
        {props.fresh && <NoteLine note={{ ok: true, text: props.fresh }} />}
        {due && file.valid_until && (
          <div className={file.expired ? "due-note late" : "due-note"} role="status">
            <p className="num">{l.dueNote(file, formatDate(file.valid_until))}</p>
            <button
              type="button"
              className="ghost compact with-icon"
              disabled={busy}
              onClick={swap.onPick}
            >
              <Replace aria-hidden="true" />
              {l.replace}
            </button>
          </div>
        )}
        <input
          ref={picker}
          type="file"
          hidden
          accept={FILE_TYPES}
          onChange={(event) => {
            const [next] = event.target.files ?? [];
            if (next) void replace(next);
            event.target.value = "";
          }}
        />
        <FileLines file={file} />
        <fieldset className="plain">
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
              <input
                type="date"
                min={DAY_FIRST}
                max={DAY_LAST}
                value={valid}
                onChange={(event) => setValid(event.target.value)}
              />
              {!due && <span className="form-hint">{l.validHint}</span>}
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
                    <button
                      type="button"
                      aria-label={`${l.removeProduct}: ${row.name}`}
                      title={l.removeProduct}
                      onClick={() => setProducts(products.filter((item) => item.id !== row.id))}
                    >
                      <X aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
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
            <SearchNote search={search} none={t.lookup.noProduct} left={offer.length} />
            {offer.length > 0 && (
              <div className="product-picks">
                {offer.map((row) => (
                  <button
                    key={row.id}
                    className="ghost compact"
                    type="button"
                    onClick={() => take(row)}
                  >
                    {row.name}
                  </button>
                ))}
              </div>
            )}
            <SearchCut search={search} limit={PICK.few} />
          </div>
        </fieldset>
        {/* На телефоне 3 кнопки в ряд шире экрана: на виду «Сохранить», остальное в «Ещё» (T62). */}
        <ActionBar
          busy={busy}
          fault={error}
          main={{ label: props.more ? l.saveNext : l.save, submit: true, disabled: !title.trim() }}
          items={[
            fileLink(file),
            ...(due || file.archived ? [] : [swap]),
            {
              label: file.archived ? l.fromArchive : l.toArchive,
              icon: file.archived ? ArchiveRestore : Archive,
              onPick: toggleArchive,
            },
          ]}
        />
      </form>
    </Modal>
  );
}

// Раздел «Документы»: база файлов CRM (S30). Загружают и правят каталог и технолог.
export default function Documents({ me }: { me: Me }) {
  const canEdit = me.actions.includes("library.edit");
  const [text, setText] = useKept("documents.text", "");
  const query = useDebounced(text.trim());
  const [kind, setKind] = useKept("documents.kind", "");
  const [view, setView] = useStartView("active");
  const archived = view === "archive";
  // «Истекает срок» видит тот, кто ведёт базу: остальным заменить документ нельзя.
  const due = view === "due" && canEdit;
  // «Ждут клиенты» (D-310): документы, которых нет в базе, а менеджеры их просят.
  const wanted = view === "wanted" && canEdit;
  // «Без товара»: после загрузки пачкой видно, что ещё не разобрано (T62, круг 114).
  const bare = view === "bare" && canEdit;
  const { files: waiting, papers, bare: loose } = useContext(Waits);
  useViews(
    [
      { key: "active", label: l.active },
      ...(canEdit
        ? [
            { key: "wanted", label: l.asks.view, count: papers, alarm: papers > 0 },
            { key: "due", label: l.due, count: waiting, alarm: waiting > 0 },
            { key: "bare", label: l.bare.view, count: loose },
          ]
        : []),
      { key: "archive", label: l.archive },
    ],
    view,
    setView,
  );
  // Вид новых файлов человек выбирает в меню кнопки «Загрузить файлы»: забыть его нельзя (T62).
  const [newKind, setNewKind] = useState("other");
  const [kindMenu, setKindMenu] = useState<HTMLElement | null>(null);
  const closeKinds = useCallback(() => setKindMenu(null), []);
  const [open, setOpen] = useState<LibraryFile | null>(null);
  const [fresh, setFresh] = useState("");
  const [added, setAdded] = useState<{ done: number; failed: string[]; bare: boolean } | null>(
    null,
  );
  const [busy, setBusy] = useState("");
  const picker = useRef<HTMLInputElement>(null);
  const list = useList<LibraryFile, LibraryPage>(
    (offset) =>
      getJson<LibraryPage>(API, {
        ...{ q: query, kind, archived: String(archived), offset },
        ...(due ? { due: "true" } : {}),
        ...(bare ? { bare: "true" } : {}),
      }),
    `${query}|${kind}|${archived}|${due}|${bare}`,
  );
  useDayTurn(list.reload); // «срок истёк» считается от сегодня
  const total = list.data?.total ?? 0;

  // Файл правили, убрали в архив или заменили: список и число в меню читают себя заново.
  function moved() {
    list.reload();
    filesMoved();
  }

  async function add(files: File[]) {
    setAdded(null);
    const failed: string[] = [];
    let done = 0;
    for (const [at, file] of files.entries()) {
      setBusy(t.sendingFile(at + 1, files.length));
      try {
        await upload(API, file, { kind: newKind });
        done += 1;
      } catch (problem) {
        failed.push(l.failed(file.name, problemText(problem)));
      }
    }
    setAdded({ done, failed, bare: needsProduct({ kind: newKind, products: [] }) });
    setBusy("");
    moved();
  }

  // Файлы без товара разбирают подряд: следующий — тот, что стоит в списке ниже.
  const row = list.items.findIndex((file) => file.id === open?.id);
  const after = bare && row >= 0 ? (list.items[row + 1] ?? list.items[row - 1] ?? null) : null;

  return (
    <>
      <SectionHead hint={wanted ? l.asks.hint : due ? l.dueHint : bare ? l.bare.hint : l.hint}>
        {canEdit && !archived && !due && !wanted && !bare && (
          <>
            <button
              className="primary with-icon"
              type="button"
              disabled={busy !== ""}
              aria-haspopup="true"
              aria-expanded={kindMenu !== null}
              onClick={(event) => setKindMenu(kindMenu ? null : event.currentTarget)}
            >
              <Upload aria-hidden="true" />
              {busy || l.upload}
            </button>
            {kindMenu && (
              <Flyout anchor={kindMenu} label={l.uploadKind} onClose={closeKinds}>
                {KINDS.map((key) => {
                  const Icon = KIND_ICONS[key] ?? FileText;
                  return (
                    <button
                      type="button"
                      key={key}
                      onClick={() => {
                        setNewKind(key);
                        closeKinds();
                        picker.current?.click();
                      }}
                    >
                      <Icon aria-hidden="true" />
                      {t.libraryKinds[key]}
                    </button>
                  );
                })}
              </Flyout>
            )}
            <input
              ref={picker}
              type="file"
              hidden
              multiple
              accept={FILE_TYPES}
              onChange={(event) => {
                void add(Array.from(event.target.files ?? []));
                event.target.value = "";
              }}
            />
          </>
        )}
      </SectionHead>
      {wanted && (
        <QualityAsks
          onGiven={(file) => {
            setOpen(file);
            setFresh(l.asks.given);
          }}
        />
      )}
      {!wanted && (
        <>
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
            <select
              value={kind}
              aria-label={l.kind}
              onChange={(event) => setKind(event.target.value)}
            >
              <option value="">{l.allKinds}</option>
              {KINDS.map((key) => (
                <option key={key} value={key}>
                  {t.libraryKinds[key]}
                </option>
              ))}
            </select>
            {list.data && <span className="count num">{l.count(total)}</span>}
          </div>
          {/* Отказ стоял в зелёной полосе после «Загружено файлов: 0» и читался как успех (T62). */}
          {added && added.done > 0 && !bare && (
            <NoteLine note={{ ok: true, text: l.uploaded(added.done) }} />
          )}
          {added && added.done > 0 && added.bare && !bare && (
            <p className="muted hint">
              {l.bare.after}{" "}
              <button className="link" type="button" onClick={() => setView("bare")}>
                {l.bare.open}
              </button>
            </p>
          )}
          {added?.failed.map((line, index) => (
            <ErrorLine key={`${index}|${line}`} text={line} acted />
          ))}
          {list.error && <ErrorLine text={list.error} onRetry={list.reload} />}
          {list.data && total === 0 && !query && !kind && (
            <Empty
              title={due ? l.dueEmpty : bare ? l.bare.empty : archived ? l.emptyArchive : l.empty}
              hint={!archived && !due && !bare && canEdit ? l.emptyHint : undefined}
            />
          )}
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
                            needsProduct(file)
                              ? l.bare.none
                              : t.shortList(file.products.map((row) => row.name)),
                            // Без срока CRM не предупредит, что документ пора менять.
                            file.kind === "quality" && !file.valid_until && l.noTerm,
                            file.note,
                          ]
                            .filter(Boolean)
                            .join(DOT)}
                        </small>
                      </span>
                      <span className="file-side num">
                        {file.valid_until && (
                          <span
                            className={`badge ${file.expired ? "bad" : file.soon ? "check-question" : ""}`}
                          >
                            {validLine(file)}
                          </span>
                        )}
                        <small>
                          {t.chat.size(file.size)}
                          {DOT}
                          {l.sent(file.sent)}
                        </small>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {list.items.length < total && (
            <MoreButton busy={list.busy} failed={list.failed} onMore={list.more} />
          )}
          {!list.data && !list.error && <p className="muted loading">{t.loading}</p>}
        </>
      )}
      {open && !canEdit && <FileCard file={open} onClose={() => setOpen(null)} />}
      {open && canEdit && (
        <FileEditor
          key={open.id}
          file={open}
          fresh={fresh}
          more={after !== null}
          onClose={(changed) => {
            setOpen(changed ? after : null);
            setFresh("");
            if (changed) moved();
          }}
          onReplaced={(file) => {
            setOpen(file);
            setFresh(l.replaced);
            moved();
          }}
        />
      )}
    </>
  );
}
