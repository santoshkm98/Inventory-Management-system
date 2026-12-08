import { useState } from "react";
import { useAuth } from "../auth";
import { api, errorText } from "../lib/api";
import { dateTime } from "../lib/format";
import { useApp } from "../state";
import { Chip, Field, Modal } from "./ui";

const STATE = { pending: ["low", "Waiting for approval"], approved: ["ok", "Approved"], rejected: ["out", "Rejected"] };

function Ask({ po, onClose }) {
  const { bump, toast } = useApp();
  const [kind, setKind] = useState("change");
  const [detail, setDetail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title={`Change or cancel ${po.number}`} onClose={onClose} submitLabel="Send for approval" busy={busy} error={error}
           onSubmit={async () => {
             setBusy(true);
             try {
               await api.post(`/api/automation/orders/${po.id}/changes`, { kind, detail });
               toast("Sent to the Purchase Manager"); bump(); onClose();
             } catch (e) { setError(errorText(e)); setBusy(false); }
           }}>
      <Field label="What to do"><select value={kind} onChange={(e) => setKind(e.target.value)}>
        <option value="change">Change quantity or date</option>
        <option value="cancel">Cancel what has not arrived</option></select></Field>
      <Field label="What the vendor should read"><textarea rows={3} maxLength={300} value={detail} onChange={(e) => setDetail(e.target.value)} /></Field>
    </Modal>
  );
}

function Row({ po, change }) {
  const { can } = useAuth();
  const { bump, toast } = useApp();
  const [rejecting, setRejecting] = useState(false);
  const [note, setNote] = useState("");
  const decide = async (decision) => {
    try {
      await api.post(`/api/automation/changes/${change.id}/decision`, { decision, note: note.trim() || null });
      toast(decision === "approved" ? "Approved. Confirm and send the message to the vendor." : "Rejected");
    } catch (e) { toast(errorText(e)); }
    bump();
  };
  const [cls, label] = STATE[change.state];
  return (
    <div className="orow plainrow">
      <span className="an"><b>{po.number}: {change.kind === "cancel" ? "Cancel" : "Change"}</b>
        <small className="plain">{change.detail}</small>
        <small className="plain">Asked by {change.asked_by}, {dateTime(change.asked_at)}{change.decided_by ? ` · ${change.state} by ${change.decided_by}` : ""}{change.note ? ` · ${change.note}` : ""}</small></span>
      <span className="pa"><Chip cls={cls} label={label} />
        {change.state === "pending" && can("approve_award") && (rejecting ? (
          <>
            <input type="text" className="pr" placeholder="Reason" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} aria-label="Reason" />
            <button type="button" className="btn s" onClick={() => decide("rejected")}>Confirm reject</button>
            <button type="button" className="btn s" onClick={() => setRejecting(false)}>Cancel</button>
          </>) : (
          <>
            <button type="button" className="btn s" onClick={() => setRejecting(true)}>Reject</button>
            <button type="button" className="btn s p" onClick={() => decide("approved")}>Approve</button>
          </>))}
      </span>
    </div>
  );
}

/** Changes to purchase orders: asked by Procurement, approved by the Purchase Manager. */
export default function PoChanges({ orders }) {
  const { can } = useAuth();
  const [asking, setAsking] = useState(null);
  const changes = orders.flatMap((po) => (po.changes || []).map((change) => ({ po, change })));
  const open = can("manage_rfq") ? orders.filter((po) => !po.complete && !(po.changes || []).some((c) => c.state === "pending")) : [];
  if (!changes.length && !open.length) return null;
  return (
    <section className="panel mb">
      <div className="ph"><h2>Order changes</h2>
        <span className="by">{open.map((po) => (
          <button key={po.id} type="button" className="btn s" onClick={() => setAsking(po)}>Change or cancel {po.number}</button>))}</span></div>
      {changes.length === 0 ? <p className="mu">No changes asked for.</p> : changes.map(({ po, change }) => <Row key={change.id} po={po} change={change} />)}
      {asking && <Ask po={asking} onClose={() => setAsking(null)} />}
    </section>
  );
}
