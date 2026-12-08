import { useState } from "react";
import { useAuth } from "../auth";
import { Async, Chip, Empty } from "../components/ui";
import { useApi } from "../hooks";
import { api, errorText } from "../lib/api";
import { dateTime, fmt, rupees } from "../lib/format";
import { useApp } from "../state";

const POSITION = { above: ["out", "Above target"], below: ["ok", "Below target"], in_line: ["ok", "In line"],
                   no_reference: ["r-cancelled", "Nothing to compare"] };
const MOVE = { counter: ["low", "Counter-offer"], accept: ["ok", "Accept the price"], stop: ["r-cancelled", "Stop and decide"],
               send: ["low", "Send the draft"], waiting: ["r-ordered", "Waiting for vendor"],
               no_reference: ["r-cancelled", "Your call"] };
const ROUND = { draft: "Draft, not sent", sent: "Sent, no reply yet", answered: "Answered", declined: "Vendor declined" };

export const mailLink = (subject, body) => `mailto:?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;

/** A letter the person sends from their own mail: open it there or copy it. */
export function Letter({ subject, body, children }) {
  const { toast } = useApp();
  const copy = async (text, what) => {
    try { await navigator.clipboard.writeText(text); toast(`${what} copied`); } catch { toast("Copying is not available here. Select the text and copy it."); }
  };
  return (
    <div className="qd">
      <div className="qd-s"><span>Subject</span><b>{subject}</b></div>
      <textarea readOnly aria-label="Email" value={body} rows={Math.min(16, body.split("\n").length + 2)} />
      <div className="qd-a" style={{ marginTop: 10 }}>
        <a className="btn s" href={mailLink(subject, body)}>Open in mail app</a>
        <button type="button" className="btn s" onClick={() => copy(body, "Email")}>Copy email</button>
        {children}
      </div>
    </div>
  );
}

function Vendor({ v, onReply, inTable }) {
  const { can } = useAuth();
  const { bump, toast } = useApp();
  const [asks, setAsks] = useState({});
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const draft = v.rounds.at(-1)?.status === "draft" ? v.rounds.at(-1) : null;
  const canDraft = can("use_agents") && v.next_move !== "waiting" && !inTable;
  const value = (l) => asks[l.request_line_id] ?? (l.suggested_ask === null ? "" : String(l.suggested_ask));

  const run = async (call, done) => {
    setBusy(true);
    try {
      const result = await call();
      if (done) toast(done);
      bump();
      return result;
    } catch (e) {
      toast(errorText(e));
      return null;
    } finally {
      setBusy(false);
    }
  };

  const write = async () => {
    const body = {};
    for (const l of v.lines) {
      const text = value(l).trim();
      if (!text) continue;
      const n = Number(text);
      if (!(n > 0)) { toast("Enter a price above zero"); return; }
      body[l.request_line_id] = n;
    }
    if (!Object.keys(body).length) { toast("Enter the price to ask for"); return; }
    const made = await run(() => api.post(`/api/purchasing/rfqs/${v.rfq_id}/counter`, { asks: body }), "Counter-offer drafted");
    if (made) setNote(made.note || "");
  };

  return (
    <div className="nego">
      <div className="nego-h"><h3>{v.supplier}</h3><Chip cls={MOVE[v.next_move][0]} label={MOVE[v.next_move][1]} />
        <span className="mu">{v.advice}</span></div>
      <table className="dense">
        <thead><tr><th>Part</th><th className="n">Quoted</th><th className="n">Target</th><th>Against target</th>
          <th className="c-sup">Why this target</th><th className="n">Ask for</th></tr></thead>
        <tbody>
          {v.lines.map((l) => (
            <tr key={l.request_line_id}>
              <td className="nm"><b>{l.name}</b><small className="plain">{fmt(l.qty)} units{l.in_time === false ? " · arrives late" : ""}</small></td>
              <td className="n"><b>{rupees(l.quoted)}</b></td>
              <td className="n">{l.target === null ? "–" : rupees(l.target)}</td>
              <td><Chip cls={POSITION[l.position][0]} label={POSITION[l.position][1]} />
                {l.gap_pct !== null && <small className="plain">{l.gap_pct > 0 ? "+" : ""}{l.gap_pct}%</small>}</td>
              <td className="c-sup mu">{l.evidence.join("; ") || "–"}</td>
              <td className="n">{canDraft
                ? <input type="text" inputMode="decimal" className="pq" aria-label={`Price to ask ${v.supplier} for ${l.name}`}
                         value={value(l)} onChange={(e) => setAsks({ ...asks, [l.request_line_id]: e.target.value })} />
                : "–"}</td>
            </tr>))}
        </tbody>
      </table>
      {v.rounds.length > 0 && (
        <ol className="rounds">
          {v.rounds.map((r) => (
            <li key={r.id}>
              <b>Round {r.number}</b> <span className="mu">{ROUND[r.status]}{r.sent_at ? ` · sent ${dateTime(r.sent_at)}` : ""}</span>
              <div className="mu">{r.asks.map((a) => `${a.part}: quoted ${rupees(a.quoted_price)}, asked ${rupees(a.asking_price)}${a.replied_price === null ? "" : `, replied ${rupees(a.replied_price)} (${a.moved_pct}% down)`}`).join(" · ")}</div>
            </li>))}
        </ol>)}
      {note && <p className="mu" role="status">{note}</p>}
      {draft && (
        <Letter subject={draft.subject} body={draft.body}>
          {can("manage_rfq") && <button type="button" className="btn s p" disabled={busy}
            onClick={() => run(() => api.post(`/api/purchasing/counters/${draft.id}/sent`, {}), "Marked as sent")}>Mark as sent</button>}
        </Letter>)}
      {inTable && <p className="mu">The counter-offer draft is in <b>Messages to vendors</b> above.</p>}
      <div className="qd-a">
        {canDraft && <button type="button" className={`btn s ${v.next_move === "counter" ? "p" : ""}`} disabled={busy} onClick={write}>
          {busy ? "Working" : draft ? "Draft again" : "Draft counter-offer"}</button>}
        {onReply && v.next_move === "waiting" && <button type="button" className="btn s p" onClick={() => onReply(v)}>Record the vendor's reply</button>}
      </div>
    </div>
  );
}

/** Each vendor's quote against a target price, the counter-offers so far, and what to do next. */
export default function Negotiation({ requestId, onReply, drafted = [] }) {
  const state = useApi(`/api/purchasing/${requestId}/negotiation`);
  return (
    <section className="panel mb">
      <div className="ph"><h2>Negotiation</h2></div>
      <Async state={state}>
        {(d) => (d.vendors.length === 0 ? <Empty>No live quote to negotiate</Empty>
          : d.vendors.map((v) => <Vendor key={`${v.rfq_id}-${v.rounds.length}-${v.lines.map((l) => l.quoted).join("-")}`} v={v} onReply={onReply} inTable={drafted.includes(v.supplier_id)} />))}
      </Async>
    </section>
  );
}
