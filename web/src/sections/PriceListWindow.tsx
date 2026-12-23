import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { getJson, postJson } from "../api";
import { problemText, useAgain } from "../hooks";
import { t } from "../strings";
import type { PriceSending, PriceTemplate } from "../types";
import { Empty, ErrorLine, Modal, Reading, SectionLink } from "../ui";

const API = "/api/v1/prices";
const p = t.prices;

// «+» → Прайс-лист файлом (S34): шаблон раздела «Прайс» уходит в этот диалог файлом.
// Цены система берёт из 1С в момент отправки. История раздела «Прайс» хранит отправку.
export default function PriceListWindow(props: {
  dialogId: number;
  onClose: (sent: boolean) => void;
}) {
  const [templates, setTemplates] = useState<PriceTemplate[] | null>(null);
  const [listId, setListId] = useState<number | null>(null);
  const [format, setFormat] = useState<"pdf" | "xlsx">("pdf");
  const [caption, setCaption] = useState("");
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    getJson<PriceTemplate[]>(`${API}/lists`)
      .then((rows) => {
        if (!active) return;
        setTemplates(rows);
        if (rows.length > 0) setListId(rows[0].id);
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [again]);

  const chosen = templates?.find((row) => row.id === listId) ?? null;

  async function send(event: FormEvent) {
    event.preventDefault();
    if (!chosen) return;
    setBusy(true);
    try {
      await postJson<PriceSending>(`${API}/send`, {
        spec: chosen.spec,
        title: chosen.title,
        format,
        dialog_id: props.dialogId,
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
                onChange={(event) => setListId(Number(event.target.value))}
              >
                {templates.map((row) => (
                  <option key={row.id} value={row.id}>
                    {row.title}
                  </option>
                ))}
              </select>
            </label>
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
              <textarea
                rows={2}
                maxLength={1000}
                value={caption}
                onChange={(event) => setCaption(event.target.value)}
              />
            </label>
          </>
        )}
        {!templates && <Reading error={error} onRetry={retry} />}
        {templates && error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary" type="submit" disabled={busy || !chosen}>
            {busy ? t.loading : p.sendNow}
          </button>
        </div>
      </form>
    </Modal>
  );
}
