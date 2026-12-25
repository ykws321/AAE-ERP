import { useEffect, useState } from "react";
import { Share } from "lucide-react";
import { getFile } from "../api";
import { problemText } from "../hooks";
import { boxedIn, paperOf, setShower } from "../papers";
import type { Paper } from "../papers";
import { t } from "../strings";
import { ErrorLine, Modal } from "../ui";

const w = t.paper;

// Файл в CRM с экрана «Домой» на iPhone (D-324). На остальных устройствах окна нет: файл открывает
// вкладка браузера. Стоит рядом с разделами, как AskHost.
export function PaperHost() {
  const [shown, setShown] = useState<{ paper: Paper; turn: number }>();
  useEffect(() => {
    if (!boxedIn()) return;
    let turn = 0;
    const show = (paper: Paper) => setShown({ paper, turn: ++turn });
    const press = (event: MouseEvent) => {
      const paper = paperOf(event.target);
      if (!paper) return;
      event.preventDefault();
      show(paper);
    };
    setShower(show);
    document.addEventListener("click", press, true);
    return () => {
      setShower(null);
      document.removeEventListener("click", press, true);
    };
  }, []);
  if (!shown) return null;
  return <PaperWindow key={shown.turn} paper={shown.paper} onClose={() => setShown(undefined)} />;
}

const fileOf = (blob: Blob, name: string) => new File([blob], name, { type: blob.type });

function PaperWindow({ paper, onClose }: { paper: Paper; onClose: () => void }) {
  const [file, setFile] = useState(() => (paper.blob ? fileOf(paper.blob, paper.name) : null));
  const [error, setError] = useState("");
  const [turn, setTurn] = useState(0);

  // Файл готов до нажатия: меню iPhone открывается только сразу после касания.
  useEffect(() => {
    if (!paper.href) return;
    let active = true;
    getFile(paper.href)
      .then((got) => {
        if (active) setFile(fileOf(got.blob, paper.name || got.name));
      })
      .catch((problem: unknown) => {
        if (active) setError(problemText(problem));
      });
    return () => {
      active = false;
    };
  }, [paper, turn]);

  function again() {
    setError("");
    setTurn((value) => value + 1);
  }

  async function hand(ready: File) {
    setError("");
    try {
      await navigator.share({ files: [ready] });
    } catch (problem) {
      // Человек закрыл меню — это не ошибка. Меню уже открыто — второе не нужно.
      const code = problem instanceof DOMException ? problem.name : "";
      if (code !== "AbortError" && code !== "InvalidStateError") setError(w.failed);
    }
  }

  return (
    <Modal title={file?.name ?? w.title} onClose={onClose}>
      {file?.type.startsWith("image/") && paper.href && (
        <img className="paper-photo" src={paper.href} alt={file.name} />
      )}
      {file && <p className="muted">{w.hint(t.chat.size(file.size))}</p>}
      {!file && !error && <p className="muted loading">{t.loading}</p>}
      {error && <ErrorLine text={error} onRetry={file ? undefined : again} />}
      <div className="actions">
        <button
          className="primary compact with-icon"
          type="button"
          disabled={!file}
          onClick={() => file && void hand(file)}
        >
          <Share aria-hidden="true" />
          {w.hand}
        </button>
      </div>
    </Modal>
  );
}
