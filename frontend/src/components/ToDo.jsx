import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth";
import { Icon } from "../icons";
import { dateShort, fmt, plural } from "../lib/format";
import { urgencyChip } from "../lib/status";
import { Chip, Empty, Seg } from "./ui";

function Task({ t, onGo }) {
  const word = t.key.startsWith("p") ? "promised" : "by";
  const when = [t.due ? `${word} ${dateShort(t.due)}` : null,
                t.waiting_days ? `waiting ${plural(t.waiting_days, "day")}` : null].filter(Boolean).join(" · ");
  return (
    <li>
      <Link className={`todo-item ${t.urgency}`} to={t.href} onClick={onGo}>
        <span className="todo-text">
          <b>{t.title}</b>
          <small>{t.ref} · {t.detail}{when ? ` · ${when}` : ""}</small>
          {t.urgency !== "normal" && <span><Chip {...urgencyChip(t.urgency)} /></span>}
        </span>
        <span className="todo-go">{t.button}<Icon name="chevR" size={14} /></span>
      </Link>
    </li>
  );
}

/** The person's own list, in a panel at the side so it is there on every page without taking
 * a place in the menu. `data` is what /api/my-work returns. */
export default function ToDo({ data, onClose }) {
  const { user } = useAuth();
  const [view, setView] = useState("now");
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const list = data ? (view === "now" ? data.todo : data.waiting) : [];
  const oversight = data && data.plant.length > 0;
  return (
    <div className="todo-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <aside className="todo" role="dialog" aria-modal="true" aria-label="To do">
        <div className="todo-head">
          <div><h2>{oversight ? "Where things are waiting" : "To do"}</h2><small>{user.name}</small></div>
          <button type="button" className="ib" aria-label="Close" onClick={onClose}><Icon name="x" /></button>
        </div>
        {!data ? <Empty>Loading</Empty> : oversight ? (
          <ul>
            {data.plant.map((p) => (
              <li key={p.what}>
                <Link className="todo-item" to={p.href} onClick={onClose}>
                  <span className="todo-text"><b>{p.what}</b><small>Waiting for {p.role}</small></span>
                  <span className="todo-go">{fmt(p.count)}<Icon name="chevR" size={14} /></span>
                </Link>
              </li>))}
          </ul>
        ) : (
          <>
            <Seg label="Which" value={view} onChange={setView}
                 options={[["now", "For you now", data.todo.length], ["later", "Waiting or later", data.waiting.length]]} />
            {list.length === 0 ? <Empty>{view === "now" ? "Nothing is waiting for you" : "Nothing here"}</Empty>
              : <ul>{list.map((t) => <Task key={t.key} t={t} onGo={onClose} />)}</ul>}
          </>)}
      </aside>
    </div>
  );
}
