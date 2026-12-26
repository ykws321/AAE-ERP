import { useState } from "react";
import type { FormEvent } from "react";
import { Search } from "lucide-react";
import { getJson, postJson } from "../api";
import { DOT, formatDate, today } from "../format";
import { problemText, useSearch, PICK } from "../hooks";
import { previewFacts } from "../prices";
import { t } from "../strings";
import type {
  Addressee,
  PriceClient,
  PricePreview,
  PriceSending,
  PriceSetup,
  PriceSpec,
} from "../types";
import { nameText } from "../dialogName";
import { ErrorLine, LongText, Modal, OnecLate, SearchCut, SearchNote } from "../ui";
import PriceTypeFit from "./PriceTypeFit";
import RecipientField from "./RecipientField";

const API = "/api/v1/prices";
const p = t.prices;

// Окно «Прайс клиенту»: клиент, формат, текст. Файл уходит в диалог клиента.
export default function PriceSendWindow(props: {
  setup: PriceSetup;
  title: string;
  spec: PriceSpec;
  listId: number | null;
  // Просмотр этого прайса: он меняется, когда человек берёт цены или индустрии клиента.
  doc: PricePreview;
  onIndustries: (ids: number[]) => void;
  onType: (id: number) => void;
  onClose: (sent: string | null) => void;
}) {
  const [text, setText] = useState("");
  const search = useSearch(text, (q) => getJson<PriceClient[]>(`${API}/clients`, { q }));
  const [client, setClient] = useState<PriceClient | null>(null);
  const [person, setPerson] = useState<Addressee>({ contact_id: null });
  const [format, setFormat] = useState<"pdf" | "xlsx">("pdf");
  // Пока человек текст не правил, дата в нём — дата цен того прайса, который уйдёт.
  const [typed, setTyped] = useState<string | null>(null);
  const caption =
    typed ?? p.defaultCaption(props.title, formatDate(props.doc.price_date ?? today()));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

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
        ...person,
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
        <OnecLate what="prices" />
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
            <SearchNote search={search} none={t.lookup.noClient} />
            {search.rows.length > 0 && (
              <ul className="price-found">
                {search.rows.map((row) => (
                  <li key={row.id}>
                    <button type="button" onClick={() => setClient(row)}>
                      <span>
                        <b>{nameText(row.name)}</b>
                        <small>{[row.city, row.activity].filter(Boolean).join(DOT)}</small>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <SearchCut search={search} limit={PICK.clients} />
          </>
        )}
        {client && (
          <div className="price-client">
            <span>
              <b>{nameText(client.name)}</b>
              <small>{[client.city, client.activity].filter(Boolean).join(DOT)}</small>
            </span>
            <button
              className="link"
              type="button"
              onClick={() => {
                setClient(null);
                setPerson({ contact_id: null });
              }}
            >
              {p.otherClient}
            </button>
          </div>
        )}
        {client && <RecipientField clientId={client.id} value={person} onChange={setPerson} />}
        <PriceTypeFit
          setup={props.setup}
          own={client?.price_type}
          chosen={props.spec.price_types}
          onTake={props.onType}
        />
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
        <p className="muted num">{previewFacts(props.doc).join(DOT)}</p>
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
          <LongText
            rows={3}
            limit={1000}
            value={caption}
            onChange={(event) => setTyped(event.target.value)}
          />
        </label>
        {error && <ErrorLine text={error} />}
        <div className="actions">
          <button className="primary" type="submit" disabled={busy || !client || !props.doc.total}>
            {busy ? t.loading : p.sendNow}
          </button>
        </div>
      </form>
    </Modal>
  );
}
