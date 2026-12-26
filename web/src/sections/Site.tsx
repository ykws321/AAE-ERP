import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  Eye,
  ImagePlus,
  Link2,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  Trash2,
  Unlink,
  Upload,
} from "lucide-react";
import { askFirst } from "../ask";
import { getJson, isChanged, postJson, upload } from "../api";
import { DOT, cleanMoney, cleanNumber, formatMoment, plainNumber } from "../format";
import { problemText, useAgain, useReveal, useTypedText } from "../hooks";
import { useViews, useStartView } from "../nav";
import {
  changeLabel,
  changeValue,
  cutAt,
  fieldProblemText,
  newCat,
  newProduct,
  newTask,
  numberField,
  oneLine,
  pathLabel,
  photoSrc,
  pickLabels,
  goodsPrice,
  leadItem,
  linkNote,
  movesText,
  priceText,
  problemMap,
  putAt,
  textGroups,
  textRows,
  withProduct,
  withoutProduct,
} from "../site";
import type {
  SiteAsk,
  SiteAskAnswer,
  SiteCatalogItem,
  SiteCat,
  SiteContent,
  SiteGroup,
  SiteLead,
  SitePreview,
  SiteProduct,
  SiteSchema,
  SiteState,
  SiteTask,
} from "../site";
import { errorText, t } from "../strings";
import { dropUndo, offerUndo } from "../undo";
import {
  Empty,
  ErrorLine,
  FaultLine,
  ForeignTypes,
  LongText,
  Modal,
  NoteLine,
  Reading,
  SectionHead,
} from "../ui";
import type { Fault, Note } from "../ui";
import ClientName from "./ClientName";
import LinkedText from "./LinkedText";
import PhoneLink from "./PhoneLink";

const API = "/api/v1/site";
const s = t.site;
const PROBLEMS_SHOWN = 12;

type Problems = Map<string, string>;
type Change = (next: SiteContent) => void;
// Строку убрали 1 нажатием: полоса «Вернуть» ставит её на место, правки после этого целы (п.46).
// Раньше путь назад был 1 — «Вернуть в черновик» всю прошлую версию (T62, круг 121).
type Remove = (name: string, next: SiteContent, back: (now: SiteContent) => SiteContent) => void;

// Поле формы: подпись, счётчик знаков, текст ошибки под полем.
// Цвет товара и подборки: образец открывает палитру, рядом — код цвета (T62).
function ColorLine(props: { value: string; problem?: string; onChange: (value: string) => void }) {
  return (
    <label
      className={["field", "site-field", props.problem && "has-problem"].filter(Boolean).join(" ")}
    >
      <span className="site-field-head">
        <span>{s.fields.hex}</span>
      </span>
      <span className="site-color">
        <input
          type="color"
          aria-label={s.fields.hex}
          value={/^#[0-9a-f]{6}$/i.test(props.value) ? props.value : "#000000"}
          onChange={(event) => props.onChange(event.target.value)}
        />
        <input
          value={props.value}
          aria-invalid={Boolean(props.problem)}
          onChange={(event) => props.onChange(event.target.value)}
        />
      </span>
      {props.problem && <small className="field-problem">{fieldProblemText(props.problem)}</small>}
    </label>
  );
}

function Line(props: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  max?: number;
  problem?: string;
  rows?: number;
  hint?: string;
  type?: "text" | "tel" | "email" | "url";
  inputMode?: "decimal";
  onBlur?: () => void;
}) {
  const id = useId();
  const tip = props.problem ? fieldProblemText(props.problem) : props.hint;
  const over = props.max !== undefined && props.value.length > props.max;
  return (
    <label
      className={["field", "site-field", props.problem && "has-problem"].filter(Boolean).join(" ")}
    >
      <span className="site-field-head">
        <span>{props.label}</span>
        {props.max !== undefined && (
          <small className={over ? "num over" : "num"}>
            {s.count(props.value.length, props.max)}
          </small>
        )}
      </span>
      {props.rows ? (
        <textarea
          rows={props.rows}
          value={props.value}
          aria-invalid={Boolean(props.problem)}
          aria-describedby={tip ? id : undefined}
          onChange={(event) => props.onChange(event.target.value)}
        />
      ) : (
        <input
          type={props.type ?? "text"}
          inputMode={props.inputMode}
          value={props.value}
          aria-invalid={Boolean(props.problem)}
          aria-describedby={tip ? id : undefined}
          onChange={(event) => props.onChange(event.target.value)}
          onBlur={props.onBlur}
        />
      )}
      {tip && (
        <small id={id} className={props.problem ? "field-problem" : "form-hint"}>
          {tip}
        </small>
      )}
    </label>
  );
}

// Число товара. Пока человек печатает, в поле стоит его текст: «0,» как число — это 0, запятая
// пропадала, и вес «0,5» кг становился 5 (T62, круг 110).
export function NumberLine(props: {
  label: string;
  value: number | string | null;
  onChange: (value: number | string | null) => void;
  money?: boolean;
  problem?: string;
  hint?: string;
}) {
  const [typed, setTyped] = useState<string | null>(null);
  const shown = plainNumber(String(props.value));
  return (
    <Line
      label={props.label}
      value={typed ?? (typeof props.value === "number" ? shown : (props.value ?? ""))}
      inputMode="decimal"
      problem={props.problem}
      hint={props.hint}
      onChange={(text) => {
        setTyped(text);
        props.onChange(numberField(text, props.money ? cleanMoney : cleanNumber));
      }}
      onBlur={() => setTyped(null)}
    />
  );
}

export function Choice(props: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
  problem?: string;
  hint?: ReactNode;
}) {
  return (
    <label
      className={["field", "site-field", props.problem && "has-problem"].filter(Boolean).join(" ")}
    >
      <span className="site-field-head">
        <span>{props.label}</span>
      </span>
      <select
        value={props.value}
        aria-invalid={Boolean(props.problem)}
        onChange={(event) => props.onChange(event.target.value)}
      >
        {/* Выбора нет в списке (товар удалили) или он пуст: иначе список показал бы первую строку,
            а «Опубликовать» отказал бы без видимой причины (T62). */}
        {!props.options.some((option) => option.value === props.value) && (
          <option value={props.value} disabled>
            {props.value ? t.keptUnknown : t.notChosen}
          </option>
        )}
        {props.options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      {props.problem && <small className="field-problem">{fieldProblemText(props.problem)}</small>}
      {!props.problem && props.hint}
    </label>
  );
}

function Part({
  title,
  hint,
  actions,
  children,
}: {
  title: string;
  hint?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="site-part">
      <div className="site-part-head">
        <h2>{title}</h2>
        {actions}
      </div>
      {hint && <p className="muted hint">{hint}</p>}
      {children}
    </section>
  );
}

// Образец товара: малая копия фото из CRM или цвет товара.
function Swatch({ product }: { product: SiteProduct }) {
  const src = photoSrc(product.photo);
  return (
    <span className="site-swatch" style={{ background: product.hex }} aria-hidden="true">
      {src && <img src={src} alt="" loading="lazy" />}
    </span>
  );
}

function MainPart({
  draft,
  schema,
  change,
  problems,
}: {
  draft: SiteContent;
  schema: SiteSchema;
  change: Change;
  problems: Problems;
}) {
  return (
    <>
      <Part title={s.layoutHead} hint={s.layoutHint}>
        <div className="site-layouts" role="radiogroup" aria-label={s.layoutHead}>
          {schema.layouts.map((key) => (
            <button
              key={key}
              type="button"
              role="radio"
              aria-checked={draft.layout === key}
              className="site-layout"
              onClick={() => change({ ...draft, layout: key })}
            >
              <b>{s.layouts[key]?.name ?? key}</b>
              <span>{s.layouts[key]?.text}</span>
            </button>
          ))}
        </div>
      </Part>
      <Part title={s.contactsHead} hint={s.contactsHint}>
        <div className="site-grid">
          {schema.contacts.map((field) => (
            <Line
              key={field.key}
              label={t.siteContacts[field.key] ?? field.key}
              value={draft.contacts[field.key] ?? ""}
              max={field.max}
              type={
                field.kind === "phone"
                  ? "tel"
                  : field.kind === "email"
                    ? "email"
                    : field.kind === "url"
                      ? "url"
                      : "text"
              }
              problem={problems.get(`contacts.${field.key}`)}
              onChange={(value) =>
                change({ ...draft, contacts: { ...draft.contacts, [field.key]: value } })
              }
            />
          ))}
        </div>
      </Part>
      <Part title={s.companyHead}>
        <div className="site-grid">
          {schema.company.map((field) => (
            <div key={field.key} className={field.kind === "multiline" ? "site-wide" : undefined}>
              <Line
                label={t.siteCompany[field.key] ?? field.key}
                value={draft.company[field.key] ?? ""}
                max={field.max}
                rows={field.kind === "multiline" ? 8 : undefined}
                problem={problems.get(`company.${field.key}`)}
                onChange={(value) =>
                  change({ ...draft, company: { ...draft.company, [field.key]: value } })
                }
              />
            </div>
          ))}
        </div>
      </Part>
    </>
  );
}

function TextsPart({
  draft,
  schema,
  change,
  problems,
}: {
  draft: SiteContent;
  schema: SiteSchema;
  change: Change;
  problems: Problems;
}) {
  const heads: Record<string, string> = {
    both: s.textsBoth,
    palette: s.textsPalette,
    task: s.textsTask,
  };
  return (
    <>
      {textGroups(schema.texts).map((group) => (
        <Part key={group.key} title={heads[group.key]}>
          <div className="site-grid">
            {group.fields.map((field) => (
              <div
                key={field.key}
                className={
                  field.format === "plain" || field.format === "say" ? undefined : "site-wide"
                }
              >
                <Line
                  label={t.siteTexts[field.key] ?? field.key}
                  value={draft.texts[field.key] ?? ""}
                  max={field.max}
                  rows={textRows(field)}
                  hint={field.format === "say" ? s.sayHint : undefined}
                  problem={problems.get(`texts.${field.key}`)}
                  onChange={(value) => {
                    const flat = field.format === "plain" || field.format === "say";
                    const next = flat ? oneLine(value) : value;
                    change({ ...draft, texts: { ...draft.texts, [field.key]: next } });
                  }}
                />
              </div>
            ))}
          </div>
        </Part>
      ))}
    </>
  );
}

function CrmLink({
  product,
  link,
  typed,
  onPick,
}: {
  typed: boolean; // тип цен сайта выбран: без него цены 1С на сайт не идут
  product: SiteProduct;
  link: SiteCatalogItem | undefined;
  onPick: (item: SiteCatalogItem | null) => void;
}) {
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<SiteCatalogItem[] | null>(null);
  const [error, setError] = useState("");
  const search = () => {
    setError("");
    getJson<SiteCatalogItem[]>(`${API}/catalog`, { q: query })
      .then(setFound)
      .catch((problem) => setError(problemText(problem)));
  };
  return (
    <div className="site-crm">
      <b>{s.crmHead}</b>
      <p className="muted hint">{typed ? s.crmHint : s.crmNoType}</p>
      {product.crm ? (
        <p className="site-crm-linked">
          {s.crmLinked} {link ? link.name : s.crmGone(product.crm)}{" "}
          <button className="ghost compact with-icon" type="button" onClick={() => onPick(null)}>
            <Unlink aria-hidden="true" />
            {s.crmUnlink}
          </button>
        </p>
      ) : (
        <form
          className="site-crm-search"
          onSubmit={(event) => {
            event.preventDefault();
            search();
          }}
        >
          <input
            aria-label={s.crmSearch}
            placeholder={s.crmSearch}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          <button className="ghost compact with-icon" type="submit">
            <Search aria-hidden="true" />
            {s.crmSearch}
          </button>
        </form>
      )}
      {error && <ErrorLine text={error} />}
      {found && !product.crm && (
        <ul className="site-crm-found">
          {found.length === 0 && <li className="muted">{t.lookup.noProduct}</li>}
          {found.map((item) => (
            <li key={item.id}>
              <button className="link with-icon" type="button" onClick={() => onPick(item)}>
                <Link2 aria-hidden="true" />
                {item.name}
              </button>
              {typed && <small className="num">{goodsPrice(item)}</small>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ProductForm(props: {
  product: SiteProduct;
  link: SiteCatalogItem | undefined;
  typed: boolean;
  onPick: (item: SiteCatalogItem) => void;
  index: number;
  isNew: boolean;
  draft: SiteContent;
  schema: SiteSchema;
  problems: Problems;
  onChange: (next: SiteProduct) => void;
  onRemove: () => void;
}) {
  const { product, index, schema, problems } = props;
  const [uploading, setUploading] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const file = useRef<HTMLInputElement>(null);
  const at = (field: string) => problems.get(`products.${index}.${field}`);
  const set = (field: keyof SiteProduct, value: SiteProduct[keyof SiteProduct]) =>
    props.onChange({ ...product, [field]: value });
  const sendPhoto = (picked: File | undefined) => {
    if (!picked) return;
    setUploading(true);
    setNote(null);
    upload<{ photo: string }>(`${API}/photos`, picked)
      .then((answer) => set("photo", answer.photo))
      .catch((problem) => setNote({ ok: false, text: problemText(problem) }))
      .finally(() => {
        setUploading(false);
        if (file.current) file.current.value = "";
      });
  };
  const text = (field: "name" | "short" | "note" | "pack", rows?: number) => (
    <Line
      label={s.fields[field]}
      value={product[field]}
      max={schema.product_text[field]}
      rows={rows}
      problem={at(field)}
      onChange={(value) => set(field, value)}
    />
  );
  return (
    <div className="site-form">
      <div className="site-photo">
        <Swatch product={product} />
        <div>
          <b>{s.photo}</b>
          <p className="muted hint">
            {product.photo && !photoSrc(product.photo) ? s.photoTexture : s.photoHint}
          </p>
          <input
            ref={file}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            hidden
            onChange={(event) => sendPhoto(event.target.files?.[0])}
          />
          <button
            className="ghost compact with-icon"
            type="button"
            disabled={uploading}
            onClick={() => file.current?.click()}
          >
            <ImagePlus aria-hidden="true" />
            {uploading ? s.photoUploading : s.photoUpload}
          </button>
          <NoteLine note={note} />
          {at("photo") && <small className="field-problem">{fieldProblemText(at("photo"))}</small>}
        </div>
      </div>
      <div className="site-grid">
        {props.isNew ? (
          <Line
            label={s.newId}
            value={product.id}
            max={40}
            problem={at("id")}
            onChange={(value) => set("id", value.toLowerCase())}
          />
        ) : null}
        {text("name")}
        {text("short")}
        {text("pack")}
        <NumberLine
          label={s.fields.kg}
          value={product.kg}
          problem={at("kg")}
          onChange={(value) => set("kg", value)}
        />
        {/* Цена есть в 1С — на сайт идёт она, и править здесь нечего. */}
        {props.link?.price ? (
          <div className="field">
            {s.fields.price}
            <b className="num site-onec-price">{priceText(props.link.price)}</b>
            <small>{linkNote(props.link)}</small>
          </div>
        ) : (
          <NumberLine
            label={s.fields.price}
            value={product.price}
            money
            problem={at("price")}
            hint={props.link && props.typed ? linkNote(props.link) : undefined}
            onChange={(value) => set("price", value)}
          />
        )}
        <Choice
          label={s.fields.cat}
          value={product.cat}
          problem={at("cat")}
          options={props.draft.cats.map((cat) => ({ value: cat.id, label: cat.name || s.noName }))}
          onChange={(value) => set("cat", value)}
        />
        <Choice
          label={s.fields.mat}
          value={product.mat}
          problem={at("mat")}
          options={schema.materials.map((key) => ({
            value: key,
            label: t.siteMaterials[key] ?? key,
          }))}
          onChange={(value) => set("mat", value)}
        />
        <ColorLine
          value={product.hex}
          problem={at("hex")}
          onChange={(value) => set("hex", value)}
        />
        <div className="site-wide">{text("note", 2)}</div>
        <label className="site-check">
          <input
            type="checkbox"
            checked={product.hidden}
            onChange={(event) => set("hidden", event.target.checked)}
          />
          {s.fields.hidden}
        </label>
      </div>
      <CrmLink
        product={product}
        link={props.link}
        typed={props.typed}
        onPick={(item) => {
          if (item) props.onPick(item);
          set("crm", item?.id ?? null);
        }}
      />
      <div className="actions">
        <button className="ghost danger with-icon" type="button" onClick={props.onRemove}>
          <Trash2 aria-hidden="true" />
          {s.removeProduct}
        </button>
      </div>
    </div>
  );
}

function CatsPart({
  draft,
  schema,
  change,
  remove,
  problems,
}: {
  draft: SiteContent;
  schema: SiteSchema;
  change: Change;
  remove: Remove;
  problems: Problems;
}) {
  const setCat = (index: number, next: SiteCat) =>
    change({ ...draft, cats: draft.cats.map((row, at) => (at === index ? next : row)) });
  return (
    <Part
      title={s.catsHead}
      hint={s.catsHint}
      actions={
        draft.cats.length < schema.limits.cats && (
          <button
            className="ghost compact with-icon"
            type="button"
            onClick={() => change({ ...draft, cats: [...draft.cats, newCat(draft)] })}
          >
            <Plus aria-hidden="true" />
            {s.addCat}
          </button>
        )
      }
    >
      <div className="site-rows">
        {draft.cats.map((cat, index) => (
          <div key={index} className="site-row-form">
            <Line
              label={s.fields.name}
              value={cat.name}
              max={schema.cat_text.name}
              problem={problems.get(`cats.${index}.name`)}
              onChange={(value) => setCat(index, { ...cat, name: value })}
            />
            <Choice
              label={s.fields.band}
              value={cat.band}
              problem={problems.get(`cats.${index}.band`)}
              options={draft.products.map((row) => ({
                value: row.id,
                label: row.name || s.noName,
              }))}
              onChange={(value) => setCat(index, { ...cat, band: value })}
            />
            <Choice
              label={s.fields.flow}
              value={cat.flow}
              problem={problems.get(`cats.${index}.flow`)}
              options={schema.flows.map((key) => ({ value: key, label: t.siteFlows[key] ?? key }))}
              onChange={(value) => setCat(index, { ...cat, flow: value })}
            />
            <button
              className="icon-button"
              type="button"
              aria-label={s.removeCat}
              title={s.removeCat}
              onClick={() =>
                remove(
                  cat.name || s.noName,
                  { ...draft, cats: cutAt(draft.cats, index) },
                  (now) => ({
                    ...now,
                    cats: putAt(now.cats, index, cat),
                  }),
                )
              }
            >
              <Trash2 aria-hidden="true" />
            </button>
          </div>
        ))}
      </div>
    </Part>
  );
}

function ProductsPart(props: {
  crm: Record<string, SiteCatalogItem>;
  typed: boolean;
  draft: SiteContent;
  saved: SiteContent;
  schema: SiteSchema;
  change: Change;
  remove: Remove;
  problems: Problems;
}) {
  const { draft, schema, change, remove, problems } = props;
  const [open, setOpen] = useState<number | null>(null);
  // Товары 1С, выбранные сейчас: сервер назовёт их после записи черновика.
  const [picked, setPicked] = useState<Record<string, SiteCatalogItem>>({});
  const linkOf = ({ crm }: SiteProduct) => (crm ? (picked[crm] ?? props.crm[crm]) : undefined);
  const shown = useReveal<HTMLLIElement>(open);
  const savedIds = new Set(props.saved.products.map((row) => row.id));
  const catName = new Map(draft.cats.map((cat) => [cat.id, cat.name]));
  const setProduct = (index: number, next: SiteProduct) =>
    change({ ...draft, products: draft.products.map((row, at) => (at === index ? next : row)) });
  return (
    <>
      <CatsPart {...{ draft, schema, change, remove, problems }} />
      <Part
        title={s.productsHead}
        actions={
          draft.products.length < schema.limits.products && (
            <button
              className="ghost compact with-icon"
              type="button"
              onClick={() => {
                change({ ...draft, products: [...draft.products, newProduct(draft)] });
                setOpen(draft.products.length);
              }}
            >
              <Plus aria-hidden="true" />
              {s.addProduct}
            </button>
          )
        }
      >
        <ul className="site-products">
          {draft.products.map((product, index) => {
            const bad = [...problems.keys()].some((path) => path.startsWith(`products.${index}.`));
            return (
              <li
                key={index}
                className={open === index ? "open" : undefined}
                ref={open === index ? shown : undefined}
              >
                <button
                  className="site-product"
                  type="button"
                  aria-expanded={open === index}
                  onClick={() => setOpen(open === index ? null : index)}
                >
                  <Swatch product={product} />
                  <span className="site-product-name">
                    <b>{product.name || s.noName}</b>
                    <small>{catName.get(product.cat) || product.cat}</small>
                  </span>
                  <span className="num">{priceText(linkOf(product)?.price ?? product.price)}</span>
                  {product.hidden && <span className="badge">{s.hiddenMark}</span>}
                  {bad && <span className="badge site-bad">!</span>}
                </button>
                {open === index && (
                  <ProductForm
                    product={product}
                    link={linkOf(product)}
                    typed={props.typed}
                    onPick={(item) => setPicked({ ...picked, [item.id]: item })}
                    index={index}
                    isNew={!savedIds.has(product.id) || problems.has(`products.${index}.id`)}
                    draft={draft}
                    schema={schema}
                    problems={problems}
                    onChange={(next) => setProduct(index, next)}
                    onRemove={() => {
                      setOpen(null);
                      remove(product.name || s.noName, withoutProduct(draft, index), (now) =>
                        withProduct(now, draft, index),
                      );
                    }}
                  />
                )}
              </li>
            );
          })}
        </ul>
      </Part>
    </>
  );
}

// Представления, где правят черновик сайта.
const EDITED = ["main", "texts", "products", "tasks"];

// Выбор товаров галочками: группа подборки, хиты.
function ProductPicks({
  draft,
  picked,
  onChange,
  label,
}: {
  draft: SiteContent;
  picked: string[];
  onChange: (ids: string[]) => void;
  label: string;
}) {
  const chosen = new Set(picked);
  const labels = pickLabels(draft.products);
  // Отметка товара, которого уже нет, уходит с первой же правкой: своей галочки у неё нет.
  const alive = picked.filter((id) => labels.has(id));
  return (
    <fieldset className="site-picks" aria-label={label}>
      {draft.products.map((product) => (
        <label key={product.id} className={chosen.has(product.id) ? "on" : undefined}>
          <input
            type="checkbox"
            checked={chosen.has(product.id)}
            onChange={(event) =>
              onChange(
                event.target.checked
                  ? [...alive, product.id]
                  : alive.filter((id) => id !== product.id),
              )
            }
          />
          {labels.get(product.id)}
        </label>
      ))}
    </fieldset>
  );
}

function TaskForm(props: {
  task: SiteTask;
  index: number;
  draft: SiteContent;
  schema: SiteSchema;
  problems: Problems;
  onChange: (next: SiteTask) => void;
  onRemove: () => void;
  onRemoveGroup: (at: number) => void;
}) {
  const { task, index, schema, problems } = props;
  const at = (field: string) => problems.get(`tasks.${index}.${field}`);
  const text = (field: "title" | "short" | "cap" | "what" | "base") => (
    <Line
      label={s.fields[field]}
      value={task[field]}
      max={schema.task_text[field]}
      problem={at(field)}
      onChange={(value) => props.onChange({ ...task, [field]: value })}
    />
  );
  const setGroup = (number: number, next: { name: string; ids: string[] }) =>
    props.onChange({
      ...task,
      groups: task.groups.map((row, place) => (place === number ? next : row)),
    });
  return (
    <div className="site-form">
      <div className="site-grid">
        {text("title")}
        {text("short")}
        {text("cap")}
        {text("what")}
        {text("base")}
        <Choice
          label={s.fields.scene}
          value={task.scene}
          problem={at("scene")}
          options={schema.scenes.map((key) => ({
            value: key,
            label: t.siteScenes[key || "none"] ?? key,
          }))}
          onChange={(value) => props.onChange({ ...task, scene: value })}
        />
        <ColorLine
          value={task.hex}
          problem={at("hex")}
          onChange={(value) => props.onChange({ ...task, hex: value })}
        />
      </div>
      {task.groups.map((group, number) => (
        <div key={number} className="site-group">
          <div className="site-group-head">
            <Line
              label={s.groupName}
              value={group.name}
              max={schema.group_name}
              problem={problems.get(`tasks.${index}.groups.${number}.name`)}
              onChange={(value) => setGroup(number, { ...group, name: value })}
            />
            <button
              className="icon-button"
              type="button"
              aria-label={s.removeGroup}
              title={s.removeGroup}
              onClick={() => props.onRemoveGroup(number)}
            >
              <Trash2 aria-hidden="true" />
            </button>
          </div>
          <ProductPicks
            draft={props.draft}
            picked={group.ids}
            label={s.groupItems}
            onChange={(ids) => setGroup(number, { ...group, ids })}
          />
          {problems.get(`tasks.${index}.groups.${number}.ids`) && (
            <small className="field-problem">
              {fieldProblemText(problems.get(`tasks.${index}.groups.${number}.ids`))}
            </small>
          )}
        </div>
      ))}
      <div className="actions">
        {task.groups.length < schema.limits.groups && (
          <button
            className="ghost compact with-icon"
            type="button"
            onClick={() =>
              props.onChange({ ...task, groups: [...task.groups, { name: "", ids: [] }] })
            }
          >
            <Plus aria-hidden="true" />
            {s.addGroup}
          </button>
        )}
        <button className="ghost danger with-icon" type="button" onClick={props.onRemove}>
          <Trash2 aria-hidden="true" />
          {s.removeTask}
        </button>
      </div>
    </div>
  );
}

function TasksPart({
  draft,
  schema,
  change,
  remove,
  problems,
}: {
  draft: SiteContent;
  schema: SiteSchema;
  change: Change;
  remove: Remove;
  problems: Problems;
}) {
  const [open, setOpen] = useState<number | null>(null);
  const shown = useReveal<HTMLLIElement>(open);
  // Группы подборки: одна и та же подборка, другой их список.
  const regroup = (now: SiteContent, at: number, turn: (rows: SiteGroup[]) => SiteGroup[]) => ({
    ...now,
    tasks: now.tasks.map((row, place) =>
      place === at ? { ...row, groups: turn(row.groups) } : row,
    ),
  });
  return (
    <>
      <Part title={s.hitsHead} hint={s.hitsHint}>
        <ProductPicks
          draft={draft}
          picked={draft.hits}
          label={s.hitsHead}
          onChange={(ids) => change({ ...draft, hits: ids })}
        />
        {problems.get("hits") && (
          <small className="field-problem">{fieldProblemText(problems.get("hits"))}</small>
        )}
      </Part>
      <Part
        title={s.tasksHead}
        hint={s.tasksHint}
        actions={
          draft.tasks.length < schema.limits.tasks && (
            <button
              className="ghost compact with-icon"
              type="button"
              onClick={() => {
                change({ ...draft, tasks: [...draft.tasks, newTask(draft)] });
                setOpen(draft.tasks.length);
              }}
            >
              <Plus aria-hidden="true" />
              {s.addTask}
            </button>
          )
        }
      >
        <ul className="site-products">
          {draft.tasks.map((task, index) => (
            <li
              key={index}
              className={open === index ? "open" : undefined}
              ref={open === index ? shown : undefined}
            >
              <button
                className="site-product"
                type="button"
                aria-expanded={open === index}
                onClick={() => setOpen(open === index ? null : index)}
              >
                <span className="site-swatch" style={{ background: task.hex }} aria-hidden="true" />
                <span className="site-product-name">
                  <b>{task.title || s.noName}</b>
                  <small>
                    {task.groups
                      .map((group) => group.name)
                      .filter(Boolean)
                      .join(DOT)}
                  </small>
                </span>
              </button>
              {open === index && (
                <TaskForm
                  task={task}
                  index={index}
                  draft={draft}
                  schema={schema}
                  problems={problems}
                  onChange={(next) =>
                    change({
                      ...draft,
                      tasks: draft.tasks.map((row, at) => (at === index ? next : row)),
                    })
                  }
                  onRemove={() => {
                    setOpen(null);
                    remove(
                      task.title || s.noName,
                      { ...draft, tasks: cutAt(draft.tasks, index) },
                      (now) => ({ ...now, tasks: putAt(now.tasks, index, task) }),
                    );
                  }}
                  onRemoveGroup={(at) => {
                    const group = task.groups[at];
                    remove(
                      group.name || s.noName,
                      regroup(draft, index, (rows) => cutAt(rows, at)),
                      (now) => regroup(now, index, (rows) => putAt(rows, at, group)),
                    );
                  }}
                />
              )}
            </li>
          ))}
        </ul>
      </Part>
    </>
  );
}

function AgentPart({
  dirty,
  canPublish,
  onAnswer,
}: {
  dirty: boolean;
  canPublish: boolean;
  onAnswer: (answer: SiteAskAnswer) => void;
}) {
  const [text, setText] = useTypedText("site.ask", "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [asks, setAsks] = useState<SiteAsk[] | null>(null);
  const load = useCallback(() => {
    getJson<SiteAsk[]>(`${API}/asks`)
      .then(setAsks)
      .catch((problem) => setError(problemText(problem)));
  }, []);
  useEffect(load, [load, again]);
  const send = () => {
    setBusy(true);
    setError("");
    postJson<SiteAskAnswer>(`${API}/ask`, { text })
      .then((answer) => {
        setText(null);
        onAnswer(answer);
        // Отказ стоит под своим полем, а не в шапке раздела (T62, круг 45).
        if (answer.ask.state === "refused") {
          const lines = answer.problems.map(
            (row) =>
              `${pathLabel(row.path, answer.state.draft)}\u00a0— ${fieldProblemText(row.code)}`,
          );
          setError(lines.join("; "));
        }
        load();
      })
      .catch((problem) => setError(problemText(problem)))
      .finally(() => setBusy(false));
  };
  return (
    <Part title={s.agentHead} hint={s.agentHint(canPublish)}>
      {dirty && <p className="muted">{s.dirty}</p>}
      <form
        className="site-agent"
        onSubmit={(event) => {
          event.preventDefault();
          if (text.trim()) send();
        }}
      >
        <LongText
          rows={3}
          aria-label={s.agentHead}
          placeholder={s.agentPlaceholder}
          value={text}
          limit={1000}
          onChange={(event) => setText(event.target.value)}
        />
        <button
          className="primary compact with-icon"
          type="submit"
          disabled={busy || !text.trim() || dirty}
        >
          <Sparkles aria-hidden="true" />
          {busy ? s.agentWorking : s.agentSend}
        </button>
      </form>
      {asks && error && <ErrorLine text={error} />}
      {!asks && <Reading error={error} onRetry={retry} />}
      {asks && asks.length === 0 && <Empty title={s.agentEmpty} />}
      {asks && asks.length > 0 && <p className="muted hint">{s.agentLast}</p>}
      <ul className="site-asks">
        {(asks ?? []).map((row) => (
          <li key={row.id}>
            <div className="site-ask-head">
              <b>{row.text}</b>
              <span className={`badge site-ask-${row.state}`}>
                {s.agentStates[row.state] ?? row.state}
              </span>
            </div>
            {row.say && <p>{row.say}</p>}
            {row.changes.length > 0 && (
              <ul className="site-changes">
                {row.changes.map((item, number) => (
                  <li key={number}>
                    <b>{changeLabel(item.path)}</b>{" "}
                    {item.new === null
                      ? s.agentRemoved
                      : item.old === null
                        ? s.agentAdded
                        : `${s.agentWas}: ${changeValue(item.old)} → ${s.agentNow}: ${changeValue(item.new)}`}
                  </li>
                ))}
              </ul>
            )}
            <small className="muted">
              {[formatMoment(row.at), row.by].filter(Boolean).join(DOT)}
            </small>
          </li>
        ))}
      </ul>
    </Part>
  );
}

function VersionsPart(props: {
  state: SiteState;
  busy: boolean;
  onRestore: (id: number, refused: (text: string) => void) => void;
}) {
  const { state, busy } = props;
  const [fault, setFault] = useState<Fault>(null);
  const restore = (id: number) => {
    setFault(null);
    props.onRestore(id, (text) => setFault({ at: String(id), text }));
  };
  if (state.versions.length === 0) return <Empty title={s.versionsEmpty} />;
  return (
    <Part title={s.versionsHead} hint={s.versionsHint}>
      <ul className="site-versions">
        {state.versions.map((row) => (
          <li key={row.id}>
            <span>
              <b>{s.version(row.number)}</b>{" "}
              <small className="muted">
                {[formatMoment(row.at), row.by].filter(Boolean).join(DOT)}
              </small>
              {row.note && <span className="site-version-note">{row.note}</span>}
            </span>
            <button
              className="ghost compact with-icon"
              type="button"
              disabled={busy}
              onClick={() => restore(row.id)}
            >
              <RotateCcw aria-hidden="true" />
              {s.restore}
            </button>
            <FaultLine fault={fault} at={String(row.id)} />
          </li>
        ))}
      </ul>
    </Part>
  );
}

const leadName = (row: SiteLead) => [row.company, row.name].filter(Boolean).join(DOT);

function LeadsPart({ state }: { state: SiteState }) {
  const [leads, setLeads] = useState<SiteLead[] | null>(null);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const [polled, setPolled] = useState({ at: state.leads_at, error: state.leads_error });
  useEffect(() => {
    getJson<SiteLead[]>(`${API}/leads`)
      .then(setLeads)
      .catch((problem) => setError(problemText(problem)));
  }, [again]);
  const poll = () => {
    setBusy(true);
    setNote(null);
    postJson<{ new: number; leads: SiteLead[]; at: string | null; error: string }>(
      `${API}/leads/poll`,
    )
      .then((answer) => {
        setLeads(answer.leads);
        setPolled({ at: answer.at, error: answer.error });
        // Сайт не ответил: «Новых заявок нет» было бы неправдой (T62).
        if (answer.new || !answer.error) setNote({ ok: true, text: s.leadsTaken(answer.new) });
      })
      .catch((problem) => setNote({ ok: false, text: problemText(problem) }))
      .finally(() => setBusy(false));
  };
  return (
    <Part
      title={s.leadsHead}
      hint={s.leadsHint}
      actions={
        <button className="ghost compact with-icon" type="button" disabled={busy} onClick={poll}>
          <RefreshCw aria-hidden="true" />
          {s.leadsPoll}
        </button>
      }
    >
      <NoteLine note={note} />
      {polled.at && (
        <p className="muted">
          {s.leadsAt} {formatMoment(polled.at)}
        </p>
      )}
      {/* Отказ стоял серым в хвосте строки, а до первого ответа сайта не стоял вовсе (T62). */}
      {polled.error && <ErrorLine text={errorText(polled.error)} />}
      {(error || !leads) && <Reading error={error} onRetry={retry} />}
      {leads && leads.length === 0 && <Empty title={s.leadsEmpty} />}
      <ul className="site-asks">
        {(leads ?? []).map((row) => (
          <li key={row.id}>
            <div className="site-ask-head">
              <b>{leadName(row) || <PhoneLink phone={row.phone} />}</b>
              <small className="muted">{formatMoment(row.at)}</small>
            </div>
            {leadName(row) && (
              <p>
                <PhoneLink phone={row.phone} />
              </p>
            )}
            {row.items.length > 0 && <p>{row.items.map(leadItem).join("; ")}</p>}
            {row.comment && (
              <p className="muted">
                <LinkedText text={row.comment} />
              </p>
            )}
            {row.problem && (
              <span className="badge site-bad">{row.client ? s.leadBadPhone : s.leadNoCard}</span>
            )}
            {row.client && (
              <small>
                <ClientName id={row.client_id} name={row.client} />
              </small>
            )}
          </li>
        ))}
      </ul>
    </Part>
  );
}

export function SettingsPart({
  state,
  onSaved,
}: {
  state: SiteState;
  onSaved: (next: SiteState) => void;
}) {
  const [url, setUrl] = useState(state.url);
  const [priceType, setPriceType] = useState(
    state.price_type_id ? String(state.price_type_id) : "",
  );
  const [note, setNote] = useState<Note>(null);
  const [busy, setBusy] = useState(false);
  return (
    <Part title={s.settingsHead}>
      <form
        className="site-grid site-settings"
        onSubmit={(event) => {
          event.preventDefault();
          setBusy(true);
          postJson<SiteState>(`${API}/settings`, {
            url,
            price_type_id: priceType ? Number(priceType) : null,
          })
            .then((next) => {
              onSaved(next);
              setNote({ ok: true, text: t.saved });
            })
            .catch((problem) => setNote({ ok: false, text: problemText(problem) }))
            .finally(() => setBusy(false));
        }}
      >
        <Line label={s.url} value={url} type="url" max={200} hint={s.urlHint} onChange={setUrl} />
        <Choice
          label={s.priceType}
          value={priceType}
          options={[
            { value: "", label: s.priceTypeNone },
            ...state.price_types.map((row) => ({ value: String(row.id), label: row.name })),
          ]}
          onChange={setPriceType}
          hint={<ForeignTypes rows={state.foreign_types} bare={state.bare_types} />}
        />
        <div className="site-wide">
          <b>{s.keyHead}</b>
          <p className={state.key_set ? "ok-line" : "muted hint"}>
            {state.key_set ? s.keySet : s.keyMissing}
          </p>
          <NoteLine note={note} />
          <div className="actions">
            <button className="primary compact" type="submit" disabled={busy}>
              {s.saveSettings}
            </button>
          </div>
        </div>
      </form>
    </Part>
  );
}

// Сайт без телефона, WhatsApp и почты: в меню «Контакты», а внизу пусто (T62, круг 120).
const REACH = ["phone", "whatsapp", "email"];

function Status(props: {
  state: SiteState;
  dirty: boolean;
  draft: SiteContent;
  onContacts: (() => void) | null;
}) {
  const { state, dirty, draft, onContacts } = props;
  const moves = state.prices_moved ?? [];
  return (
    <div className="site-status" role="status">
      <p>
        {state.version
          ? s.live(state.version.number, formatMoment(state.version.at), state.version.by)
          : s.notPublished}
      </p>
      {dirty && <p className="site-warn">{s.dirty}</p>}
      {!dirty && state.unpublished.length > 0 && (
        <p className="site-warn">
          {s.unpublished} {state.unpublished.map((part) => s.parts[part] ?? part).join(", ")}
        </p>
      )}
      {!REACH.some((key) => draft.contacts[key]?.trim()) && (
        <p className="site-warn">
          {s.noContacts}{" "}
          {onContacts && (
            <button className="link" type="button" onClick={onContacts}>
              {s.toContacts}
            </button>
          )}
        </p>
      )}
      {moves.length > 0 && (
        <>
          <p className="site-warn">{s.pricesMoved(moves.length)}</p>
          <p className="muted">{movesText(moves)}</p>
        </>
      )}
      {state.draft_by_agent && <p className="muted">{s.byAgent}</p>}
      {state.push_error && (
        <p className="error">
          {s.pushError} {errorText(state.push_error)}
        </p>
      )}
      {state.problems.length > 0 && (
        <div className="site-problems" role="alert">
          <b>{s.problemsHead}</b>
          <ul>
            {state.problems.slice(0, PROBLEMS_SHOWN).map((row) => (
              <li key={`${row.path}:${row.code}`}>
                {pathLabel(row.path, draft)}: {fieldProblemText(row.code)}
              </li>
            ))}
          </ul>
          {state.problems.length > PROBLEMS_SHOWN && (
            <p>{s.problemsMore(state.problems.length - PROBLEMS_SHOWN)}</p>
          )}
        </div>
      )}
    </div>
  );
}

export default function Site() {
  const [view, setView] = useStartView("main");
  const [state, setState] = useState<SiteState | null>(null);
  const [draft, setDraft] = useState<SiteContent | null>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState<Note>(null);
  const [error, setError] = useState("");
  const [links, setLinks] = useState<SitePreview | null>(null);
  const [publishing, setPublishing] = useState(false);
  const [publishNote, setPublishNote] = useState("");

  // Версия черновика, с которой человек начал правку (D-236). Ответ настроек её не меняет.
  const [seen, setSeen] = useState<string | null>(null);
  const apply = useCallback((next: SiteState) => {
    setState(next);
    setSeen(next.draft_at);
    setDraft(next.draft);
    setDirty(false);
  }, []);
  const load = useCallback(() => {
    getJson<SiteState>(API)
      .then((next) => {
        setError("");
        apply(next);
      })
      .catch((problem) => setError(problemText(problem)));
  }, [apply]);
  useEffect(load, [load]);

  const views = useMemo(() => {
    const keys = ["main", "texts", "products", "tasks", "agent", "versions", "leads"];
    if (state?.can_settings) keys.push("settings");
    const labels: Record<string, string> = {
      main: s.tabMain,
      texts: s.tabTexts,
      products: s.tabProducts,
      tasks: s.tabTasks,
      agent: s.tabAgent,
      versions: s.tabVersions,
      leads: s.tabLeads,
      settings: s.tabSettings,
    };
    return keys.map((key) => ({ key, label: labels[key] }));
  }, [state?.can_settings]);
  useViews(state ? views : null, view, setView);

  const problems = useMemo(() => problemMap(state?.problems ?? []), [state]);
  const change: Change = (next) => {
    setDraft(next);
    setDirty(true);
    setNote(null);
  };

  const remove: Remove = (name, next, back) => {
    change(next);
    const put = async () => {
      setDraft((now) => now && back(now));
      setDirty(true);
      setNote(null);
    };
    offerUndo(t.undo.fact(name), put, () => undefined);
  };

  const save = async (): Promise<SiteState> => {
    const next = await postJson<SiteState>(`${API}/draft`, { draft }, seen);
    apply(next);
    return next;
  };
  // Ушли в другой раздел с правками: черновик записан, на сайт он сам не попадёт (D-210).
  const unsaved = useRef<{ draft: SiteContent; seen: string | null } | null>(null);
  useEffect(() => {
    unsaved.current = dirty && draft ? { draft, seen } : null;
  });
  useEffect(
    () => () => {
      const left = unsaved.current;
      if (left)
        void postJson(`${API}/draft`, { draft: left.draft }, left.seen).catch(() => undefined);
    },
    [],
  );
  // refused — отказ у своей строки. Без него отказ стоит в шапке, у кнопок шапки.
  const run = (
    name: string,
    work: () => Promise<void>,
    refused = (text: string) => setNote({ ok: false, text }),
  ) => {
    setBusy(name);
    setNote(null);
    work()
      .catch(async (problem) => {
        // Черновик изменил кто-то другой, а здесь правок нет: раздел показывает свежий.
        const read = () => getJson<SiteState>(API).catch(() => null);
        const fresh = isChanged(problem) && !dirty ? await read() : null;
        if (fresh) apply(fresh);
        refused(fresh ? t.changedShown : problemText(problem));
      })
      .finally(() => setBusy(""));
  };

  if (error) {
    return (
      <>
        <SectionHead />
        <ErrorLine text={error} onRetry={load} />
      </>
    );
  }
  if (!state || !draft) {
    return (
      <>
        <SectionHead />
        <p className="muted loading">{t.loading}</p>
      </>
    );
  }
  const formProps = { draft, schema: state.schema, change, remove, problems };
  // «Сохранить» стоит там, где правят черновик. В «Заявках», «Версиях» и «Агенте» сохранять нечего.
  const canSave = dirty || EDITED.includes(view);
  return (
    <>
      <SectionHead>
        <button
          className="ghost compact with-icon tight"
          type="button"
          title={s.preview}
          disabled={Boolean(busy)}
          onClick={() =>
            run("preview", async () => {
              if (dirty) await save();
              setLinks(await postJson<SitePreview>(`${API}/preview`));
            })
          }
        >
          <Eye aria-hidden="true" />
          <span>{s.preview}</span>
        </button>
        {/* Публикует директор — у остальных главное действие «Сохранить». */}
        {canSave && (
          <button
            className={state.can_publish ? "ghost compact" : "primary compact"}
            type="button"
            disabled={Boolean(busy) || !dirty}
            onClick={() =>
              run("save", async () => {
                await save();
                setNote({ ok: true, text: s.saved });
              })
            }
          >
            {s.save}
          </button>
        )}
        {state.can_publish && (
          <button
            className="primary compact with-icon"
            type="button"
            disabled={Boolean(busy)}
            onClick={() => setPublishing(true)}
          >
            <Upload aria-hidden="true" />
            {s.publish}
          </button>
        )}
      </SectionHead>
      <Status
        state={state}
        dirty={dirty}
        draft={draft}
        onContacts={view === "main" ? null : () => setView("main")}
      />
      {!state.can_publish && canSave && <p className="muted hint">{s.publishBy}</p>}
      <NoteLine note={note} />
      {links && (
        <div className="site-links">
          <p className="muted">{s.previewHint}</p>
          <a
            className="ghost compact with-icon"
            href={links.palette}
            target="_blank"
            rel="noopener noreferrer"
          >
            <Eye aria-hidden="true" />
            {s.previewPalette}
          </a>
          <a
            className="ghost compact with-icon"
            href={links.task}
            target="_blank"
            rel="noopener noreferrer"
          >
            <Eye aria-hidden="true" />
            {s.previewTask}
          </a>
        </div>
      )}
      {view === "main" && <MainPart {...formProps} />}
      {view === "texts" && <TextsPart {...formProps} />}
      {view === "products" && (
        <ProductsPart
          {...formProps}
          crm={state.crm}
          typed={state.price_type_id !== null}
          saved={state.draft}
        />
      )}
      {view === "tasks" && <TasksPart {...formProps} />}
      {view === "agent" && (
        <AgentPart
          dirty={dirty}
          canPublish={state.can_publish}
          onAnswer={(answer) => {
            apply(answer.state);
            dropUndo();
            setNote(null);
          }}
        />
      )}
      {view === "versions" && (
        <VersionsPart
          state={state}
          busy={Boolean(busy)}
          onRestore={async (id, refused) => {
            const loses = dirty || state.unpublished.length > 0;
            if (loses && !(await askFirst(s.restoreAsk))) return;
            run(
              "restore",
              async () => {
                apply(await postJson<SiteState>(`${API}/versions/${id}/restore`));
                dropUndo();
                setNote({ ok: true, text: s.restored });
              },
              refused,
            );
          }}
        />
      )}
      {view === "leads" && <LeadsPart state={state} />}
      {view === "settings" && state.can_settings && (
        <SettingsPart state={state} onSaved={dirty ? setState : apply} />
      )}
      {publishing && (
        <Modal title={s.publish} onClose={() => setPublishing(false)}>
          <form
            className="form"
            onSubmit={(event) => {
              event.preventDefault();
              run("publish", async () => {
                // На сайт уходит черновик, который человек видит (D-236).
                const at = dirty ? (await save()).draft_at : seen;
                apply(await postJson<SiteState>(`${API}/publish`, { note: publishNote }, at));
                setPublishNote("");
                setPublishing(false);
                setNote({ ok: true, text: s.published });
              });
            }}
          >
            <p>{s.publishConfirm}</p>
            <Line label={s.publishNote} value={publishNote} max={200} onChange={setPublishNote} />
            <NoteLine note={note} />
            <div className="actions">
              <button className="primary compact with-icon" type="submit" disabled={Boolean(busy)}>
                <Upload aria-hidden="true" />
                {busy === "publish" ? s.publishing : s.publish}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </>
  );
}
