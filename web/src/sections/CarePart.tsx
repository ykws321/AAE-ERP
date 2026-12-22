import { DOT } from "../format";
import { useEffect, useState } from "react";
import { getJson } from "../api";
import type { Me } from "../api";
import { claimRows, sampleRows } from "../care";
import type { CareRow } from "../care";
import { problemText } from "../hooks";
import { t } from "../strings";
import type { ClaimPage, SamplePage } from "../types";
import { ErrorLine } from "../ui";

function Part(props: { title: string; rows: CareRow[]; onOpen: (id: number) => void }) {
  if (props.rows.length === 0) return null;
  return (
    <section className="card-part">
      <h3>{props.title}</h3>
      <ul className="merges care">
        {props.rows.map((row) => (
          <li key={row.id}>
            <span>
              <b>{row.title}</b>
              <small>{row.facts.join(DOT)}</small>
              {row.late && <span className="badge late">{t.claims.late}</span>}
            </span>
            <button className="link" type="button" onClick={() => props.onOpen(row.id)}>
              {t.open}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

// Образцы и претензии клиента в его карточке. Видит тот, у кого есть раздел; пустой части нет.
export default function CarePart(props: {
  me: Me;
  clientId: number;
  // Растёт, когда закрыли окно заявки или претензии: список читается заново.
  turn: number;
  onSample: (id: number) => void;
  onClaim: (id: number) => void;
}) {
  const { clientId, turn } = props;
  const seesSamples = props.me.menu.includes("samples");
  const seesClaims = props.me.menu.includes("claims");
  const [ready, setReady] = useState(!seesSamples && !seesClaims);
  const [samples, setSamples] = useState<CareRow[]>([]);
  const [claims, setClaims] = useState<CareRow[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    Promise.all([
      seesSamples ? getJson<SamplePage>("/api/v1/samples", { client_id: clientId }) : null,
      seesClaims
        ? getJson<ClaimPage>("/api/v1/claims", { client_id: clientId, view: "all" })
        : null,
    ])
      .then(([given, wrong]) => {
        if (!active) return;
        setSamples(given ? sampleRows(given.items) : []);
        setClaims(wrong ? claimRows(wrong.items) : []);
        setReady(true);
        setError("");
      })
      .catch((problem) => active && setError(problemText(problem)));
    return () => {
      active = false;
    };
  }, [clientId, turn, seesSamples, seesClaims]);

  return (
    <>
      {/* Что именно в пути, видно по имени: строка без заголовка читалась как часть соседа. */}
      {(error || !ready) && (
        <section className="card-part">
          <h3>
            {[seesSamples && t.samples.inDeal, seesClaims && t.claims.inCard]
              .filter(Boolean)
              .join(", ")}
          </h3>
          {error ? <ErrorLine text={error} /> : <p className="muted loading">{t.loading}</p>}
        </section>
      )}
      <Part title={t.samples.inDeal} rows={samples} onOpen={props.onSample} />
      <Part title={t.claims.inCard} rows={claims} onOpen={props.onClaim} />
    </>
  );
}
