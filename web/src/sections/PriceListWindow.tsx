import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { getJson, postJson } from "../api";
import { DOT } from "../format";
import { problemText, useAgain } from "../hooks";
import { droppedText, previewFacts, specFrom } from "../prices";
import { t } from "../strings";
import type {
  PriceKindName,
  PricePreview,
  PriceSending,
  PriceSetup,
  PriceTemplate,
} from "../types";
import { Empty, ErrorLine, LongText, Modal, Reading, SectionLink } from "../ui";
import PriceTypeFit from "./PriceTypeFit";

const API = "/api/v1/prices";
const p = t.prices;

// «+» → Прайс-лист файлом (S34): шаблон раздела «Прайс» уходит в этот диалог файлом.
// Цены система берёт из 1С в момент отправки. История раздела «Прайс» хранит отправку.
export default function PriceListWindow(props: {
  dialogId: number;
  onClose: (sent: boolean) => void;
}) {
  const { dialogId } = props;
  const [templates, setTemplates] = useState<PriceTemplate[] | null>(null);
  const [setup, setSetup] = useState<PriceSetup | null>(null);
  // Тип цен из условий клиента этого диалога и согласие взять его вместо типа шаблона.
  const [own, setOwn] = useState<PriceKindName | null>(null);
  const [mine, setMine] = useState(false);
  const [doc, setDoc] = useState<PricePreview | null>(null);
  const [listId, setListId] = useState<number | null>(null);
  const [format, setFormat] = useState<"pdf" | "xlsx">("pdf");
  const [caption, setCaption] = useState("");
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    Promise.all([
      getJson<PriceTemplate[]>(`${API}/lists`),
      getJson<PriceSetup>(`${API}/setup`),
      getJson<{ price_type: PriceKindName | null }>(`${API}/dialogs/${dialogId}/type`),
    ])
      .then(([rows, data, client]) => {
        if (!active) return;
        setSetup(data);
        setOwn(client.price_type);
        setTemplates(rows);
        if (rows.length > 0) setListId(rows[0].id);
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [again, dialogId]);

  const chosen = templates?.find((row) => row.id === listId) ?? null;
  // Шаблон мог потерять индустрию или тип цен: сервер отказывал, а выбрать другой тут нечем (T62).
  const clean = chosen && setup ? specFrom(chosen.spec, setup, chosen.gone_products) : null;
  const spec = clean && { ...clean, price_types: mine && own ? [own.id] : clean.price_types };
  const wanted = spec && JSON.stringify(spec);
  const dropped = chosen && setup ? droppedText(chosen.spec, setup, chosen.gone_products) : "";

  // Что уйдёт клиенту: число товаров и дата цен.
  useEffect(() => {
    if (!wanted) return;
    let active = true;
    postJson<PricePreview>(`${API}/preview?list_id=${listId}`, JSON.parse(wanted))
      .then((data) => active && setDoc(data))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
      setDoc(null);
    };
  }, [wanted, listId]);

  async function send(event: FormEvent) {
    event.preventDefault();
    if (!chosen || !spec) return;
    setBusy(true);
    try {
      await postJson<PriceSending>(`${API}/send`, {
        spec,
        title: chosen.title,
        format,
        dialog_id: dialogId,
        caption,
        list_id: chosen.id,
      });
      props.onClose(true);
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal title={t.chat.pickPriceList} onClose={() => props.onClose(false)}>
      <form className="form card-form" onSubmit={send}>
        {templates && templates.length === 0 && (
          <Empty title={p.listsEmpty} hint={t.chat.priceListHint}>
            <SectionLink section="prices" view="build" name={t.menuShort.prices} />
          </Empty>
        )}
        {templates && templates.length > 0 && (
          <>
            <label className="field">
              {p.template}
              <select
                value={listId ?? ""}
                onChange={(event) => {
                  setListId(Number(event.target.value));
                  setError("");
                }}
              >
                {templates.map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.title}
                  </option>
                ))}
              </select>
            </label>
            {doc && <p className="muted num">{previewFacts(doc).join(DOT)}</p>}
            {dropped && <p className="notice-warn">{dropped}</p>}
            {setup && spec && (
              <PriceTypeFit
                setup={setup}
                own={own}
                chosen={spec.price_types}
                onTake={() => setMine(true)}
              />
            )}
            <fieldset className="price-part">
              <legend>{p.format}</legend>
              <span className="switch" role="group" aria-label={p.format}>
                <button
                  type="button"
                  aria-pressed={format === "pdf"}
                  onClick={() => setFormat("pdf")}
                >
                  PDF
                </button>
                <button
                  type="button"
                  aria-pressed={format === "xlsx"}
                  onClick={() => setFormat("xlsx")}
                >
                  Excel
                </button>
              </span>
            </fieldset>
            <label className="field">
              {p.caption}
              <LongText
                rows={2}
                limit={1000}
                value={caption}
                onChange={(event) => setCaption(event.target.value)}
              />
            </label>
          </>
        )}
        {!templates && <Reading error={error} onRetry={retry} />}
        {templates && error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary" type="submit" disabled={busy || !doc?.total}>
            {busy ? t.loading : p.sendNow}
          </button>
        </div>
      </form>
    </Modal>
  );
}
