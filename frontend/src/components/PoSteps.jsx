import { useState } from "react";
import { useApi } from "../hooks";
import { api, errorText } from "../lib/api";
import { dateTime, fmt } from "../lib/format";
import { Letter } from "../pages/Negotiation";
import { useApp } from "../state";
import { Async, Field, Modal } from "./ui";

const today = () => new Date(Date.now() + 5.5 * 3600 * 1000).toISOString().slice(0, 10);

/** The purchase order as a letter. The buyer sends it from their own mail, then marks it sent. */
export function SendPoModal({ po, onClose }) {
  const { bump, toast } = useApp();
  const state = useApi(`/api/purchasing/orders/${po.id}/draft`);
  const markSent = async () => {
    try {
      await api.post(`/api/purchasing/orders/${po.id}/sent`, {});
      bump();
      toast(`${po.number} marked as sent`);
      onClose();
    } catch (e) {
      toast(errorText(e));
    }
  };
  return (
    <div className="pal" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide" role="dialog" aria-modal="true" aria-label={`${po.number} to ${po.supplier}`}>
        <div className="ph"><h2>{po.number} to {po.supplier}</h2><button type="button" className="btn s" onClick={onClose}>Close</button></div>
        <p className="mu">{po.sent ? `Sent ${dateTime(po.sent.created_at)}` : po.vendor_email || ""}</p>
        <Async state={state}>
          {(d) => (
            <Letter subject={d.subject} body={d.body}>
              {!po.sent && <button type="button" className="btn s p" onClick={markSent}>Mark as sent</button>}
            </Letter>)}
        </Async>
      </div>
    </div>
  );
}

/** What the vendor said they will deliver, and when. */
export function ConfirmPoModal({ po, onClose }) {
  const { bump, toast } = useApp();
  const open = po.lines.filter((l) => l.remaining > 0);
  const [rows, setRows] = useState(() => Object.fromEntries(open.map((l) => {
    const day = l.confirmation?.date || po.promised_date;
    return [l.id, { qty: String(l.confirmation?.qty ?? l.qty), date: day < today() ? today() : day }];
  })));
  const [reference, setReference] = useState(open[0]?.confirmation?.reference || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (id, key, value) => setRows({ ...rows, [id]: { ...rows[id], [key]: value } });

  const save = async () => {
    const lines = {};
    for (const l of open) {
      const qty = Number(rows[l.id].qty);
      if (!Number.isInteger(qty) || qty < 0) { setError("Quantities are whole numbers."); return; }
      if (!rows[l.id].date) { setError("Give the delivery date."); return; }
      lines[l.id] = { qty, date: rows[l.id].date };
    }
    setBusy(true);
    setError("");
    try {
      await api.post(`/api/purchasing/orders/${po.id}/confirm`, { lines, reference: reference.trim() || null });
      bump();
      toast(`Delivery date saved for ${po.number}`);
      onClose();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  return (
    <Modal title={`Delivery date for ${po.number}`} onClose={onClose} onSubmit={save} submitLabel="Save" busy={busy} error={error}>
      {open.map((l) => (
        <div key={l.id} className="oline c3">
          <span><b>{l.name}</b><small>{fmt(l.qty)} ordered{l.qty - l.remaining ? `, ${fmt(l.qty - l.remaining)} arrived` : ""}</small></span>
          <input type="text" inputMode="numeric" aria-label={`Total quantity confirmed for ${l.name}`} value={rows[l.id].qty} onChange={(e) => set(l.id, "qty", e.target.value)} />
          <input type="date" min={today()} aria-label={`Delivery date for ${l.name}`} value={rows[l.id].date} onChange={(e) => set(l.id, "date", e.target.value)} />
        </div>))}
      <Field label="Vendor's reference"><input type="text" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} /></Field>
    </Modal>
  );
}
