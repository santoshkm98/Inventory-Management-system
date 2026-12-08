import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth";
import BudgetCheck from "../components/BudgetCheck";
import { Async, Chip, Empty, Seg } from "../components/ui";
import { Icon } from "../icons";
import { useApi } from "../hooks";
import { api, errorText } from "../lib/api";
import { dateTime, fmt, plural, rupees } from "../lib/format";
import { useApp } from "../state";

const TABS = [["pending", "Pending"], ["approved", "Approved"], ["rejected", "Rejected"]];
const CHIP = { pending: ["low", "Awaiting approval"], approved: ["ok", "Approved"], rejected: ["out", "Rejected"] };

/** One award the buyer sent for approval. The Purchase Manager approves or rejects it. */
function AwardCard({ a, canAct }) {
  const { bump, toast } = useApp();
  const { user } = useAuth();
  const [rejecting, setRejecting] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const mine = a.submitted_by_id === user?.id;

  const decide = async (decision) => {
    if (decision === "rejected" && !note.trim()) { toast("Give a reason"); return; }
    if (decision === "approved" && a.budget.some((b) => b.over) && !note.trim()) { toast("It is over budget. Give the reason for approving it."); return; }
    setBusy(true);
    try {
      await api.post(`/api/purchasing/awards/${a.id}/decision`, { decision, note: note.trim() || null });
      toast(`${a.number} ${decision}`);
    } catch (e) {
      toast(errorText(e));
    } finally {
      bump();
      setBusy(false);
    }
  };

  return (
    <section className="panel mb prop">
      <div className="ph">
        <div>
          <h2><Link to={`/purchasing/${a.request_id}`}>{a.number}</Link> · {rupees(a.value)}</h2>
          <small className="plain">Sent by {a.submitted_by} · {dateTime(a.submitted_at)} · {plural(a.lines.length, "part")}</small>
        </div>
        <span className="chips">{a.agreed && <Chip cls="r-ordered" label="Agreed price" />}<Chip cls={CHIP[a.state][0]} label={CHIP[a.state][1]} /></span>
      </div>
      <table className="dense">
        <thead><tr><th>Part</th><th className="c-sup">Vendor</th><th className="n">Qty</th><th className="n c-xs">Price</th><th className="n">Total</th></tr></thead>
        <tbody>
          {a.lines.map((l) => (
            <tr key={l.request_line_id}>
              <td className="nm"><b><Link to={`/stock/${l.item_id}`}>{l.name}</Link></b><small>{l.code}</small></td>
              <td className="c-sup mu">{l.supplier}</td>
              <td className="n">{fmt(l.qty)}</td>
              <td className="n c-xs mu">{rupees(l.unit_price)}</td>
              <td className="n"><b>{rupees(l.total)}</b></td>
            </tr>))}
        </tbody>
      </table>
      <BudgetCheck rows={a.budget} />
      {a.state === "pending" && canAct && !mine && !rejecting && a.budget.some((b) => b.over) && (
        <input type="text" className="pr over-why" placeholder="Reason for approving over budget" maxLength={300} value={note}
               onChange={(e) => setNote(e.target.value)} aria-label="Reason for approving over budget" />)}
      <div className="pf">
        <small className="plain">
          {a.reason ? `Buyer's reason: ${a.reason}` : ""}
          {a.decided_by ? `${a.reason ? " · " : ""}${a.state === "approved" ? "Approved" : "Rejected"} by ${a.decided_by} · ${dateTime(a.decided_at)}${a.decision_note ? ` · ${a.decision_note}` : ""}` : ""}
        </small>
        {a.state === "pending" && canAct && !mine && (
          rejecting ? (
            <div className="pa">
              <input type="text" className="pr" placeholder="Reason" maxLength={300} value={note}
                     onChange={(e) => setNote(e.target.value)} aria-label="Reason" />
              <button type="button" className="btn" disabled={busy} onClick={() => decide("rejected")}>Confirm reject</button>
              <button type="button" className="btn" onClick={() => setRejecting(false)}>Cancel</button>
            </div>
          ) : (
            <div className="pa">
              <button type="button" className="btn" disabled={busy} onClick={() => setRejecting(true)}>Reject</button>
              <button type="button" className="btn p" disabled={busy} onClick={() => decide("approved")}>
                <Icon name="tick" /> Approve</button>
            </div>
          )
        )}
      </div>
    </section>
  );
}

/** Awards waiting for the Purchase Manager. Everyone who may see prices can read them. */
export default function Approvals() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const tab = params.get("status") || "pending";
  const list = useApi("/api/purchasing/approvals", { status: tab });
  const change = (value) => {
    const merged = new URLSearchParams(params);
    if (value === "pending") merged.delete("status"); else merged.set("status", value);
    setParams(merged, { replace: true });
  };
  return (
    <>
      <div className="toolbar">
        <Seg label="Status" value={tab} onChange={change} options={TABS} />
        <span className="sp">{list.data ? plural(list.data.length, "award") : ""}</span>
      </div>
      <Async state={list}>
        {(rows) => rows.length === 0
          ? <section className="panel"><Empty>{tab === "pending" ? "Nothing to approve" : "Nothing here"}</Empty></section>
          : rows.map((a) => <AwardCard key={`${a.id}-${a.state}`} a={a} canAct={can("approve_award")} />)}
      </Async>
    </>
  );
}
