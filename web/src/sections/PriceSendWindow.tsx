import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Search } from "lucide-react";
import { getJson, postJson } from "../api";
import { DOT, formatDate } from "../format";
import { problemText, useDebounced } from "../hooks";
import { t } from "../strings";
import type { PriceClient, PriceSending, PriceSetup, PriceSpec } from "../types";
import { nameText } from "../dialogName";
import { ErrorLine, Modal } from "../ui";

const API = "/api/v1/prices";
const p = t.prices;

// Окно «Прайс клиенту»: клиент, формат, текст. Файл уходит в диалог клиента.
export default function PriceSendWindow(props: {
  setup: PriceSetup;
  title: string;
  spec: PriceSpec;
  listId: number | null;
  priceDate: string | null;
  onIndustries: (ids: number[]) => void;
  onClose: (sent: string | null) => void;
}) {
  const [text, setText] = useState("");
  const query = useDebounced(text.trim());
  const [found, setFound] = useState<PriceClient[]>([]);
  const [client, setClient] = useState<PriceClient | null>(null);
  const [format, setFormat] = useState<"pdf" | "xlsx">("pdf");
  const [caption, setCaption] = useState(() =>
    p.defaultCaption(props.title, formatDate(props.priceDate ?? new Date().toISOString())),
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (query.length < 2) return;
    let active = true;
    getJson<PriceClient[]>(`${API}/clients`, { q: query })
      .then((rows) => active && setFound(rows))
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [query]);

  const fits = client
    ? props.setup.industries.filter((industry) => client.industries.includes(industry.id))
    : [];
  const same =
    fits.length > 0 &&
    fits.length === props.spec.industries.length &&
    fits.every((industry) => props.spec.industries.includes(industry.id));

  async function send(event: FormEvent) {
    event.preventDefault();
    if (!client) return;
    setBusy(true);
    try {
      await postJson<PriceSending>(`${API}/send`, {
        spec: props.spec,
        title: props.title,
        format,
        client_id: client.id,
        caption,
        list_id: props.listId,
      });
      props.onClose(p.sent(nameText(client.name)));
    } catch (problem) {
      setError(problemText(problem));
      setBusy(false);
    }
  }

  return (
    <Modal title={p.sendTitle} sticky onClose={() => props.onClose(null)}>
      <form className="form card-form price-send" onSubmit={send}>
        <p className="form-hint">{p.sendRule}</p>
        {!client && (
          <>
            <label className="search">
              <Search aria-hidden="true" />
              <input
                type="search"
                value={text}
                placeholder={p.clientSearch}
                aria-label={p.client}
                onChange={(event) => setText(event.target.value)}
              />
            </label>
            {query.length >= 2 && (
              <ul className="price-found">
                {found.map((row) => (
                  <li key={row.id}>
                    <button type="button" onClick={() => setClient(row)}>
                      <span>
                        <b>{row.name}</b>
                        <small>{[row.city, row.activity].filter(Boolean).join(DOT)}</small>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
        {client && (
          <div className="price-client">
            <span>
              <b>{nameText(client.name)}</b>
              <small>{[client.city, client.activity].filter(Boolean).join(DOT)}</small>
            </span>
            <button className="link" type="button" onClick={() => setClient(null)}>
              {p.otherClient}
            </button>
          </div>
        )}
        {fits.length > 0 && (
          <div className="price-fits">
            <p className="form-hint">{p.clientFits(fits.map((industry) => industry.name))}</p>
            {!same && (
              <button
                className="ghost"
                type="button"
                onClick={() => props.onIndustries(fits.map((industry) => industry.id))}
              >
                {p.takeIndustries}
              </button>
            )}
          </div>
        )}
        <fieldset className="price-part">
          <legend>{p.format}</legend>
          <span className="switch" role="group" aria-label={p.format}>
            <button type="button" aria-pressed={format === "pdf"} onClick={() => setFormat("pdf")}>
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
            rows={3}
            maxLength={1000}
            value={caption}
            onChange={(event) => setCaption(event.target.value)}
          />
        </label>
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary" type="submit" disabled={busy || !client}>
            {busy ? t.loading : p.sendNow}
          </button>
        </div>
      </form>
    </Modal>
  );
}
