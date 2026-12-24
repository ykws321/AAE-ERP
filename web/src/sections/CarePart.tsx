import { DOT } from "../format";
import { useEffect, useState } from "react";
import { Plus } from "lucide-react";
import { getJson } from "../api";
import type { Me } from "../api";
import { claimRows, sampleRows } from "../care";
import type { CareRow } from "../care";
import { problemText, useAgain } from "../hooks";
import { t } from "../strings";
import type { ClaimPage, SamplePage } from "../types";
import { Reading } from "../ui";

function Part(props: {
  title: string;
  rows: CareRow[];
  onOpen: (id: number) => void;
  // Кнопка «Новая претензия»: с ней часть стоит и пустой.
  add?: { label: string; onPick: () => void };
}) {
  if (props.rows.length === 0 && !props.add) return null;
  return (
    <section className="card-part">
      <h3>{props.title}</h3>
      {props.rows.length > 0 && (
        <ul className="merges">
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
      )}
      {props.add && (
        <button className="link with-icon" type="button" onClick={props.add.onPick}>
          <Plus aria-hidden="true" />
          {props.add.label}
        </button>
      )}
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
  // Нет у лида и у роли, которая претензии не принимает.
  onNewClaim?: () => void;
}) {
  const { clientId, turn } = props;
  const seesSamples = props.me.menu.includes("samples");
  const seesClaims = props.me.menu.includes("claims");
  const [ready, setReady] = useState(!seesSamples && !seesClaims);
  const [samples, setSamples] = useState<CareRow[]>([]);
  const [claims, setClaims] = useState<CareRow[]>([]);
  const [error, setError] = useState("");
  const [again, retry] = useAgain(setError);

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
  }, [clientId, turn, seesSamples, seesClaims, again]);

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
          <Reading error={error} onRetry={retry} />
        </section>
      )}
      <Part title={t.samples.inDeal} rows={samples} onOpen={props.onSample} />
      <Part
        title={t.claims.inCard}
        rows={claims}
        onOpen={props.onClaim}
        add={
          ready && props.onNewClaim ? { label: t.claims.add, onPick: props.onNewClaim } : undefined
        }
      />
    </>
  );
}
