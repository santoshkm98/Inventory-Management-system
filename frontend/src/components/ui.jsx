import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth";
import { Icon } from "../icons";
import { errorText } from "../lib/api";

export function Chip({ cls, label }) {
  return <span className={`chip ${cls}`}>{label}</span>;
}

/** Shows its children only to people whose role may do the action. The server checks it again. */
export function Can({ action, children }) {
  const { can } = useAuth();
  return can(action) ? children : null;
}

export function Seg({ label, value, onChange, options }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map(([key, text, count]) => (
        <button key={key} type="button" aria-pressed={value === key} onClick={() => onChange(key)}>
          {text}{count !== undefined && <small>{count}</small>}
        </button>
      ))}
    </div>
  );
}

export function Pager({ total, size, page, onPage }) {
  if (!total) return null;
  const pages = Math.max(1, Math.ceil(total / size));
  const start = (page - 1) * size + 1;
  const end = Math.min(total, page * size);
  const shown = [...new Set([1, pages, page - 1, page, page + 1])]
    .filter((p) => p >= 1 && p <= pages).sort((a, b) => a - b);
  const buttons = [];
  let last = 0;
  for (const p of shown) {
    if (p - last > 1) buttons.push(<span key={`gap${p}`} className="gap">…</span>);
    buttons.push(
      <button key={p} type="button" aria-label={`Page ${p}`}
              aria-current={p === page ? "page" : undefined} onClick={() => onPage(p)}>{p}</button>,
    );
    last = p;
  }
  return (
    <div className="pager">
      <span className="num">{`${start}–${end} of ${total}`}</span>
      <div>
        <button type="button" aria-label="Previous page" disabled={page <= 1}
                onClick={() => onPage(page - 1)}><Icon name="chevL" /></button>
        {buttons}
        <button type="button" aria-label="Next page" disabled={page >= pages}
                onClick={() => onPage(page + 1)}><Icon name="chevR" /></button>
      </div>
    </div>
  );
}

export function Loading() {
  return <div className="empty" role="status">Loading</div>;
}

export function Empty({ children }) {
  return <div className="empty">{children}</div>;
}

export function ErrorCard({ error, onRetry }) {
  return (
    <div className="empty" role="alert">
      <p>{errorText(error)}</p>
      {onRetry && <button type="button" className="btn s" onClick={onRetry}>Retry</button>}
    </div>
  );
}

/** Shows its content, or a retry card when the load failed, or a quiet loading line. */
export function Async({ state, children }) {
  if (state.error && !state.data) return <ErrorCard error={state.error} onRetry={state.reload} />;
  if (!state.data) return <Loading />;
  return children(state.data);
}

/** The track is three times the minimum, so the minimum tick sits a third along on every row. */
export function LevelMeter({ status, onHand, min }) {
  const fill = Math.min(100, (onHand / Math.max(min * 3, 1)) * 100);
  return (
    <span className={`lm ${status}`} role="img" aria-label={`${onHand} on hand, min ${min}`}>
      <span className="lm-t"><i style={{ width: `${fill}%` }} /><b /></span>
    </span>
  );
}

/** Vertical status history. `steps` is [{label, done, current, note}]. */
export function Stepper({ steps }) {
  return (
    <ol className="stepper">
      {steps.map((s) => (
        <li key={s.label} className={`${s.done ? "done" : ""} ${s.current ? "cur" : ""}`}>
          <span className="dotp">{s.done && <Icon name="tick" size={16} />}</span>
          <div><b>{s.label}</b>{s.note && <small>{s.note}</small>}</div>
        </li>
      ))}
    </ol>
  );
}

export function BackLink({ to, children }) {
  return <Link className="back" to={to}><Icon name="chevL" /> {children}</Link>;
}

export function Field({ label, children }) {
  return <label className="fld"><span>{label}</span>{children}</label>;
}

export function Modal({ title, onClose, children, onSubmit, submitLabel, busy, error }) {
  const first = useRef(null);
  useEffect(() => {
    const el = first.current?.querySelector("input, select, textarea");
    el?.focus();
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="pal" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <form className="modal" role="dialog" aria-modal="true" aria-label={title}
            onSubmit={(e) => { e.preventDefault(); onSubmit(); }} ref={first}>
        <div className="ph"><h2>{title}</h2>
          <button type="button" className="ib" aria-label="Close" onClick={onClose}>
            <Icon name="x" /></button></div>
        <div className="form">{children}</div>
        <div className="lerr" role="alert">{error}</div>
        <div className="modal-foot">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn p" disabled={busy}>{submitLabel}</button>
        </div>
      </form>
    </div>
  );
}
