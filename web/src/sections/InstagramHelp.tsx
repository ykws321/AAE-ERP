import { t } from "../strings";
import { Modal } from "../ui";
import OutLink from "./OutLink";

const h = t.chat.instagramHelp;

// «Как подключить Instagram» (T104): как это выглядит в работе, что Instagram не умеет и шаги от
// аккаунта до первого сообщения. Те же шаги для техники — runbook, часть 49.
export default function InstagramHelp(props: { onAdd: () => void; onClose: () => void }) {
  return (
    <Modal title={h.title} onClose={props.onClose} wide>
      <section className="card-part">
        <h3>{h.lookTitle}</h3>
        <p className="muted">{h.look}</p>
        <div className="help-chat">
          {h.talk.map(([side, who, text]) => (
            <div key={text} className={`msg ${side}`}>
              <small>{who}</small>
              <span>{text}</span>
            </div>
          ))}
        </div>
      </section>
      <section className="card-part">
        <h3>{h.limitsTitle}</h3>
        <ul className="help-list">
          {h.limits.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
      </section>
      <section className="card-part">
        <h3>{h.stepsTitle}</h3>
        <ol className="onec-steps">
          {h.steps.map((step) => (
            <li key={step.title}>
              <b>{step.title}</b> {step.text}{" "}
              {step.link && <OutLink href={step.link}>{step.linkName}</OutLink>}
            </li>
          ))}
        </ol>
      </section>
      <p className="form-hint">{h.trouble}</p>
      <div className="actions">
        <button className="primary" type="button" onClick={props.onAdd}>
          {t.chat.addInstagram}
        </button>
      </div>
    </Modal>
  );
}
