import { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth";
import { api, errorText } from "../lib/api";
import { dateShort, dateTime, fmt, plural, rupees } from "../lib/format";
import { useApp } from "../state";
import { Chip } from "./ui";

export const ALT_STATE = { waiting: ["low", "Waiting for approval"], test: ["low", "Test needed"],
                           approved: ["ok", "Approved"], rejected: ["out", "Rejected"],
                           expired: ["r-cancelled", "Expired"] };
export const RESULT = { meets: ["ok", "Meets"], fails: ["out", "Fails"], unknown: ["low", "Unknown"] };
const SIDE = { engineering: "Engineering", quality: "Quality" };
const WORD = { approved: "approved", rejected: "rejected", test: "asked for a test" };

export function Comparison({ comparison }) {
  if (!comparison.rows.length) return <p className="mu">No specifications are recorded for the original part, so nothing can be compared.</p>;
  return (
    <table className="dense">
      <thead><tr><th>Specification</th><th>Required</th><th>Alternative</th><th>Result</th></tr></thead>
      <tbody>
        {comparison.rows.map((r) => (
          <tr key={r.name}>
            <td className="nm"><b>{r.name}</b>{r.mandatory && <small className="plain">Mandatory</small>}</td>
            <td>{r.rule === "at_least" ? "At least " : r.rule === "at_most" ? "At most " : ""}{r.value} {r.unit}</td>
            <td>{r.candidate === null ? <span className="mu">Not recorded</span> : `${r.candidate} ${r.unit}`}</td>
            <td><Chip cls={RESULT[r.result][0]} label={RESULT[r.result][1]} /></td>
          </tr>))}
      </tbody>
    </table>
  );
}

/** One alternative for one product: the evidence, what it can supply, and who has decided. */
export default function AlternativeCard({ a, startOpen = false }) {
  const { can } = useAuth();
  const { bump, toast } = useApp();
  const [open, setOpen] = useState(startOpen);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const side = can("approve_engineering") ? "engineering" : can("approve_quality") ? "quality" : null;
  const post = async (path, body, message) => {
    setBusy(true);
    try { await api.post(path, body); toast(message); setNote(""); } catch (e) { toast(errorText(e)); }
    setBusy(false);
    bump();
  };
  const decide = (decision) => {
    if (decision !== "approved" && !note.trim()) { toast("Give the reason, or the test needed"); return; }
    post(`/api/alternatives/${a.id}/decision`, { decision, note: note.trim() || null }, "Your decision is saved");
  };
  const used = new Set(a.using.map((u) => u.order_id));
  const usable = a.state === "approved" ? a.orders.filter((o) => !used.has(o.order_id)) : [];
  const [cls, label] = ALT_STATE[a.state];
  return (
    <div className="alt">
      <div className="alt-h">
        <span className="an"><b><Link className="et" to={`/stock/${a.alternative_id}`}>{a.alternative}</Link> in place of <Link className="et" to={`/stock/${a.item_id}`}>{a.item}</Link></b>
          <small className="plain">For {a.product} only · {a.proposed_by ? `proposed by ${a.proposed_by}` : "proposed automatically from the recorded specifications"}</small></span>
        <span className="pa"><Chip cls={cls} label={label} />
          <button type="button" className="btn s" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide" : "Evidence"}</button></span>
      </div>
      <p className="mu">{a.supply.how}, ready {dateShort(a.supply.ready)} · {fmt(a.supply.free_stock)} free in stock{a.supply.unit_price ? ` · last paid ${rupees(a.supply.unit_price)}` : ""}
        {a.needed ? ` · ${fmt(a.needed)} needed by ${plural(a.orders.length, "order")} that will miss the original` : ""}</p>
      {open && (
        <>
          <Comparison comparison={a.comparison} />
          {a.conditions && <p>Conditions: {a.conditions}</p>}
          {a.valid_until && <p className="mu">Valid until {dateShort(a.valid_until)}</p>}
        </>)}
      {a.decisions.map((d) => (
        <p key={d.side} className="mu">{SIDE[d.side]}: {d.by} {WORD[d.decision]}, {dateTime(d.at)}{d.note ? ` · ${d.note}` : ""}</p>))}
      {side && a.state !== "expired" && (
        <div className="alt-act">
          <input type="text" className="pr" maxLength={300} placeholder="Reason or test needed" value={note} onChange={(e) => setNote(e.target.value)} aria-label="Reason or test needed" />
          <button type="button" className="btn s" disabled={busy} onClick={() => decide("rejected")}>Reject</button>
          <button type="button" className="btn s" disabled={busy} onClick={() => decide("test")}>Ask for a test</button>
          <button type="button" className="btn s p" disabled={busy} onClick={() => { setOpen(true); decide("approved"); }}>Approve for {SIDE[side]}</button>
        </div>)}
      {a.using.map((u) => (
        <p key={u.order_id}>Used on <Link className="code" to={`/orders/${u.order_id}`}>{u.order}</Link>
          {can("use_alternative") && <button type="button" className="btn s" disabled={busy}
            onClick={() => post("/api/alternatives/undo", { order_id: u.order_id, item_id: a.item_id }, `${u.order} uses the original part again`)}>Use the original again</button>}</p>))}
      {can("use_alternative") && usable.length > 0 && (
        <div className="alt-act">
          {usable.map((o) => (
            <button key={o.order_id} type="button" className="btn s" disabled={busy}
                    onClick={() => post(`/api/alternatives/${a.id}/use`, { order_id: o.order_id }, `${o.order} now uses ${a.alternative}`)}>Use on {o.order}</button>))}
        </div>)}
    </div>
  );
}
