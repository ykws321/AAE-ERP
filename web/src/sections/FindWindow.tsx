import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { Search } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { findable, findAll } from "../find";
import type { FoundGroup, Go } from "../find";
import { useSearch } from "../hooks";
import { t } from "../strings";
import { ErrorLine, Modal, SearchNote } from "../ui";

const f = t.find;

// Окно «Найти» (T62, круг 100): 1 поле ищет клиента, заказ, претензию, товар и диалог из любого
// раздела. start — прошлый поиск: он выделен, новый набирают поверх.
export default function FindWindow(props: {
  menu: string[];
  icons: Record<string, LucideIcon>;
  start: string;
  // Суммы видят не все: складу поиск по сумме не обещаем.
  sums: boolean;
  onGo: (go: Go, text: string) => void;
  onClose: () => void;
}) {
  const { menu, icons, start, onGo } = props;
  const [text, setText] = useState(start);
  const search = useSearch<FoundGroup>(text, (query) => findAll(menu, query));
  const box = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLInputElement>(null);
  // Enter нажали раньше ответа: фокус встанет на первую строку, когда она придёт.
  const hurry = useRef(false);
  const groups = search.rows.filter((group) => !group.failed);
  const silent = search.rows.filter((group) => group.failed).map((group) => t.menu[group.section]);
  const rows = () => [...(box.current?.querySelectorAll<HTMLElement>("li button") ?? [])];

  useEffect(() => field.current?.select(), []);
  useEffect(() => {
    if (!search.done || !hurry.current) return;
    hurry.current = false;
    rows()[0]?.focus();
  }, [search.done]);

  // Стрелки ведут по строкам, Enter в поле открывает первую.
  function onKey(event: KeyboardEvent) {
    const all = rows();
    const at = all.indexOf(document.activeElement as HTMLElement);
    if (event.key === "Enter" && at < 0 && event.target === field.current) {
      event.preventDefault();
      if (search.done) all[0]?.click();
      else hurry.current = true;
    }
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const next = at + (event.key === "ArrowDown" ? 1 : -1);
    if (next < 0) field.current?.focus();
    else all[next]?.focus();
  }

  return (
    <Modal title={f.title} onClose={props.onClose}>
      <div className="find" ref={box} onKeyDown={onKey}>
        <label className="search wide-search">
          <Search aria-hidden="true" />
          <input
            ref={field}
            data-type=""
            type="search"
            value={text}
            placeholder={f.placeholder}
            aria-label={f.title}
            onChange={(event) => {
              hurry.current = false;
              setText(event.target.value);
            }}
          />
        </label>
        <SearchNote search={search} none={f.none} />
        {search.rows.length === 0 && !search.busy && !search.error && (
          <ul className="find-hints">
            {findable(menu).map((code) => (
              <li key={code}>{code === "orders" && props.sums ? f.orderSum : f.hints[code]}</li>
            ))}
          </ul>
        )}
        {groups.map((group) => {
          const Icon = icons[group.section] ?? Search;
          return (
            <section key={group.section}>
              <h3>{t.menu[group.section]}</h3>
              <ul className="order-found">
                {group.items.map((item) => (
                  <li key={item.key}>
                    <button
                      type="button"
                      disabled={search.busy}
                      onClick={() => onGo(item.go, text)}
                    >
                      <Icon aria-hidden="true" />
                      <span>
                        <b>{item.title}</b>
                        {item.note && <small>{item.note}</small>}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
              {group.total > group.items.length &&
                (group.all.field ? (
                  <button className="link" type="button" onClick={() => onGo(group.all, text)}>
                    {f.all(group.total)}
                  </button>
                ) : (
                  <p className="muted search-cut">{t.lookup.cut}</p>
                ))}
            </section>
          );
        })}
        {silent.length > 0 && (
          <ErrorLine text={f.silent(silent)} onRetry={search.busy ? undefined : search.retry} />
        )}
      </div>
    </Modal>
  );
}
