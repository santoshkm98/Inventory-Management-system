import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth";
import { Async, Chip, Empty, Field, Modal, Pager, Seg } from "../components/ui";
import { useApi } from "../hooks";
import { CrumbLeaf } from "../components/Crumbs";
import { api, errorText } from "../lib/api";
import { dateShort, dateTime, fmt, plural, rupees } from "../lib/format";
import { stageChip, urgencyChip } from "../lib/status";
import AiChip from "../components/AiChip";
import Enquiries from "../components/Enquiries";
import QuantityReason from "../components/QuantityReason";
import BudgetCheck from "../components/BudgetCheck";
import Negotiation, { Letter } from "./Negotiation";
import { ConfirmPoModal, SendPoModal } from "../components/PoSteps";
import FollowUpsModal, { dueFollowUps } from "../components/FollowUps";
import StepBar from "../components/StepBar";
import PoChanges from "../components/PoChanges";
import MarketWarning from "../components/MarketWarning";
import RequestAlternatives from "../components/RequestAlternatives";
import { phaseOf, phaseSteps } from "../lib/phases";
import { useApp } from "../state";

const PAGE_SIZE = 12;
const RFQ_STATE = { waiting: ["r-requested", "Waiting"], quoted: ["r-received", "Quoted"],
                    declined: ["r-cancelled", "Declined"], no_reply: ["out", "No reply"],
                    expired: ["low", "Expired"] };
const SEND_STATE = { not_sent: ["low", "Not sent"], sent: ["r-requested", "Sent, no date yet"],
                     confirmed: ["r-ordered", "Date confirmed"] };
const REASONS = [["defective", "Defective"], ["damaged", "Damaged"], ["wrong_spec", "Wrong spec"],
                 ["short_shelf_life", "Short shelf life"], ["other", "Other"]];
const today = () => new Date(Date.now() + 5.5 * 3600 * 1000).toISOString().slice(0, 10);
const plusDays = (n) => new Date(Date.now() + 5.5 * 3600 * 1000 + n * 86400000).toISOString().slice(0, 10);

/** Runs one purchasing step and reports it. */
function useStep() {
  const { bump, toast } = useApp();
  return async (url, body, message) => {
    try {
      await api.post(url, body || {});
      bump();
      if (message) toast(message);
      return null;
    } catch (e) {
      return errorText(e);
    }
  };
}

export default function Purchasing() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const stage = params.get("stage") || "";
  const page = Number(params.get("page") || 1);
  const list = useApi("/api/purchasing", { stage, page, page_size: PAGE_SIZE });
  const counts = list.data?.counts;
  const { can } = useAuth();
  const follow = useApi("/api/purchasing/followups", undefined, can("use_agents"));
  const runs = useApi("/api/purchasing/agent-runs", { limit: 8 }, can("view_agent_runs"));
  const change = (next) => {
    const merged = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) { if (v) merged.set(k, v); else merged.delete(k); }
    setParams(merged, { replace: true });
  };
  const risks = useApi("/api/purchasing/risks", undefined, can("use_agents"));
  const [drafting, setDrafting] = useState(null);
  const due = dueFollowUps(follow.data?.no_reply, risks.data || []);
  const waiting = follow.data ? follow.data.no_reply.length + follow.data.at_risk.length : 0;
  const tabs = [["", "All", counts?.all], ["need_check", "Need check", counts?.need_check],
                ["to_quote", "To quote", counts?.to_quote],
                ["quoting", "Quoting", counts?.quoting], ["to_award", "To award", counts?.to_award],
                ["awaiting_approval", "Awaiting approval", counts?.awaiting_approval],
                ["to_order", "To order", counts?.to_order], ["on_order", "On order", counts?.on_order],
                ["received", "Received", counts?.received]];
  return (
    <>
      <div className="toolbar">
        <Seg label="Stage" value={stage} onChange={(v) => change({ stage: v, page: "" })} options={tabs} />
      </div>
      {follow.data && (waiting > 0 || due.length > 0) && (
        <section className="panel mb">
          <div className="ph"><h2>Needs follow-up</h2>
            {due.length > 0
              ? <button type="button" className="btn p" onClick={() => setDrafting(due)}>Draft {plural(due.length, "follow-up")}</button>
              : <small className="plain">{plural(waiting, "item")}</small>}</div>
          {drafting && <FollowUpsModal items={drafting} onClose={() => setDrafting(null)} />}
          <div className="folist">
          {follow.data.no_reply.map((r) => (
            <Link key={`n${r.rfq_id}`} className="orow" to={`/purchasing/${r.request_id}`}>
              <span className="an"><b>{r.supplier}</b><small className="plain">{r.number} · no reply, due {dateShort(r.reply_by)}</small></span>
              <Chip cls="out" label={`${r.days_overdue} d late`} /></Link>))}
          {[...new Map((risks.data || []).map((r) => [r.po_id, r])).values()].map((r) => (
            <Link key={`p${r.po_id}`} className="orow" to="/receiving">
              <span className="an"><b>{r.supplier}</b><small className="plain">{r.po_number} · {r.name}, promised {dateShort(r.promised_date)}</small></span>
              <Chip cls={r.days_overdue > 0 ? "out" : "low"} label={r.days_overdue > 0 ? `${r.days_overdue} d late` : `${r.days_without_stock} d without stock`} /></Link>))}
          {follow.data.at_risk.map((r) => (
            <Link key={`r${r.request_id}`} className="orow" to={`/purchasing/${r.request_id}`}>
              <span className="an"><b>{r.number}</b><small className="plain">Needed by {dateShort(r.need_by)}, still at {stageChip(r.stage).label}</small></span>
              <Chip cls="low" label={`${r.days_left} d left`} /></Link>))}
          </div>
        </section>)}
      <section className="panel flush">
        <Async state={list}>
          {(data) => (
            <>
              <table className="dense">
                <thead><tr><th>No.</th><th>Parts</th><th className="n c-un">Units</th><th className="c-by">Raised by</th>
                  <th className="c-cr">Need by</th><th className="n c-un">Vendors asked</th><th>Stage</th></tr></thead>
                <tbody>
                  {data.rows.map((r) => (
                    <tr key={r.id} className="r" tabIndex={0} onClick={() => navigate(`/purchasing/${r.id}`)}
                        onKeyDown={(e) => { if (e.key === "Enter") navigate(`/purchasing/${r.id}`); }}>
                      <td className="code"><b>{r.number}</b>
                        {r.urgency !== "normal" && !["received", "cancelled", "rejected"].includes(r.stage) && <div><Chip {...urgencyChip(r.urgency)} /></div>}</td>
                      <td className="nm"><b>{r.first_part}</b>
                        <small className="plain">{r.parts > 1 ? `+${r.parts - 1} more` : ""}</small></td>
                      <td className="n c-un">{fmt(r.units)}</td>
                      <td className="c-by">{r.requested_by}</td>
                      <td className="mu c-cr">{r.need_by ? dateShort(r.need_by) : "–"}</td>
                      <td className="n c-un">{r.vendors_asked || "–"}</td>
                      <td><Chip {...stageChip(r.stage)} />
                        {r.progress && !["done"].includes(r.progress.code) && (
                          <small className="plain">{r.progress.label}{r.progress.who ? ` · ${r.progress.who}` : ""}</small>)}</td>
                    </tr>))}
                </tbody>
              </table>
              {data.rows.length === 0 && <Empty>Nothing here</Empty>}
              <Pager total={data.total} size={PAGE_SIZE} page={page} onPage={(p) => change({ page: p === 1 ? "" : p })} />
            </>
          )}
        </Async>
      </section>
      {runs.data && runs.data.length > 0 && (
        <section className="panel mt">
          <div className="ph"><h2>Assistant activity</h2></div>
          <table className="dense">
            <tbody>
              {runs.data.map((r) => (
                <tr key={r.id}><td className="mu c-cr">{dateTime(r.created_at)}</td><td className="nm"><b>{r.summary}</b>
                  <small>{r.requisition || "–"}</small></td><td className="c-by">{r.user}</td>
                  <td>{r.ok ? <Chip cls="r-received" label="Done" /> : <Chip cls="out" label="Failed" />}</td></tr>))}
            </tbody>
          </table>
        </section>)}
    </>
  );
}

// ---------- dialogs ----------

function AskModal({ w, onClose }) {
  const step = useStep();
  const asked = new Set(w.rfqs.map((r) => r.supplier_id));
  const options = new Map();
  for (const l of w.lines) for (const v of l.vendors) if (!asked.has(v.supplier_id)) options.set(v.supplier_id, v.name);
  const [supplier, setSupplier] = useState([...options.keys()][0] || "");
  const [date, setDate] = useState(plusDays(3));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title="Ask a vendor to quote" onClose={onClose} submitLabel="Add" busy={busy} error={error}
           onSubmit={async () => {
             if (!supplier) { setError("Every approved vendor has been asked."); return; }
             setBusy(true);
             const problem = await step(`/api/purchasing/${w.id}/rfqs`, { supplier_id: Number(supplier), reply_by: date }, "Vendor added");
             if (problem) { setError(problem); setBusy(false); } else onClose();
           }}>
      <Field label="Vendor">
        <select value={supplier} onChange={(e) => setSupplier(e.target.value)}>
          {[...options].map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select></Field>
      <Field label="Reply by"><input type="date" value={date} min={today()} onChange={(e) => setDate(e.target.value)} /></Field>
    </Modal>
  );
}

function EmailModal({ w, rfq, onClose }) {
  const step = useStep();
  const { toast } = useApp();
  const state = useApi(`/api/purchasing/rfqs/${rfq.rfq_id}/draft`);
  const sent = w.rfqs.find((r) => r.rfq_id === rfq.rfq_id)?.marked_sent_at;
  return (
    <div className="pal" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide" role="dialog" aria-modal="true" aria-label={`Email to ${rfq.supplier}`}>
        <div className="ph"><h2>Email to {rfq.supplier}</h2><button type="button" className="btn s" onClick={onClose}>Close</button></div>
        <Async state={state}>
          {(d) => (
            <Letter subject={d.subject} body={d.body}>
              {sent ? <span className="mu">Sent {dateTime(sent)}</span>
                : w.allowed_actions.includes("send_rfq") && (
                  <button type="button" className="btn s p"
                          onClick={async () => {
                            const problem = await step(`/api/purchasing/rfqs/${rfq.rfq_id}/sent`, {}, "Marked as sent");
                            if (problem) toast(problem); else onClose();
                          }}>Mark as sent</button>)}
            </Letter>)}
        </Async>
      </div>
    </div>
  );
}

function QuoteModal({ w, rfq, onClose }) {
  const step = useStep();
  const mine = w.lines.filter((l) => l.vendors.some((v) => v.supplier_id === rfq.supplier_id));
  const [rows, setRows] = useState(() => Object.fromEntries(mine.map((l) => [l.id, { price: "", qty: String(l.qty), lead: "" }])));
  const [declined, setDeclined] = useState(false);
  const [moq, setMoq] = useState("");
  const [terms, setTerms] = useState("");
  const [valid, setValid] = useState("");
  const [freight, setFreight] = useState("");
  const [tax, setTax] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const { can } = useAuth();
  const [pasted, setPasted] = useState("");
  const [fileName, setFileName] = useState("");
  const [reading, setReading] = useState(false);
  const [read, setRead] = useState(null);
  const set = (id, key, value) => setRows({ ...rows, [id]: { ...rows[id], [key]: value } });

  // A text, email or PDF file becomes text here; the buyer sees it before it is read or saved.
  const upload = async (file) => {
    if (!file) return;
    setError("");
    const form = new FormData();
    form.append("file", file);
    try {
      const r = await api.post(`/api/purchasing/rfqs/${rfq.rfq_id}/upload`, form);
      setPasted(r.text);
      setRead(null);
      setFileName(r.filename);
    } catch (e) {
      setError(errorText(e));
    }
  };

  // The assistant reads the pasted reply and fills the form. Nothing is saved until the buyer saves.
  const readText = async () => {
    setReading(true);
    setError("");
    try {
      const r = await api.post(`/api/purchasing/rfqs/${rfq.rfq_id}/read-quote`, { text: pasted });
      setRead(r);
      setDeclined(r.declined);
      const next = { ...rows };
      for (const l of r.lines) {
        next[l.request_line_id] = { price: String(l.unit_price), qty: String(l.qty_offered),
                                    lead: l.lead_time_days === null ? "" : String(l.lead_time_days) };
      }
      setRows(next);
      if (r.moq) setMoq(String(r.moq));
      if (r.payment_terms) setTerms(r.payment_terms);
      if (r.valid_until) setValid(r.valid_until);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setReading(false);
    }
  };

  const submit = async () => {
    const body = { declined };
    if (pasted.trim()) body.raw_text = `${fileName ? `File: ${fileName}\n` : ""}${pasted.trim()}`;
    if (read) body.source = "read";
    if (!declined) {
      const lines = {};
      for (const l of mine) {
        const r = rows[l.id];
        if (!r.price.trim() && !r.lead.trim()) continue;
        const price = Number(r.price);
        const lead = Number(r.lead);
        if (!(price > 0)) { setError(`Enter a price above zero for ${l.name}, or leave the part empty.`); return; }
        if (!Number.isInteger(lead) || lead < 0) { setError(`Enter the lead time in days for ${l.name}.`); return; }
        lines[l.id] = { unit_price: price, qty_offered: Number(r.qty), lead_time_days: lead };
      }
      if (!Object.keys(lines).length) { setError("Enter a price for at least one part."); return; }
      body.lines = lines;
      if (moq.trim()) body.moq = Number(moq);
      if (terms.trim()) body.payment_terms = terms.trim();
      if (valid) body.valid_until = valid;
      if (freight.trim()) body.freight = Number(freight);
      if (tax.trim()) body.tax_pct = Number(tax);
    }
    setBusy(true);
    const problem = await step(`/api/purchasing/rfqs/${rfq.rfq_id}/quote`, body, declined ? "Decline recorded" : "Quote recorded");
    if (problem) { setError(problem); setBusy(false); } else onClose();
  };

  return (
    <Modal title={`Quote from ${rfq.supplier}`} onClose={onClose} onSubmit={submit} submitLabel="Save quote" busy={busy} error={error}>
      <div className="rd">
        <Field label="Vendor's file (.pdf, .eml or .txt)">
          <input type="file" accept=".pdf,.eml,.txt" onChange={(e) => upload(e.target.files[0])} /></Field>
        <Field label="Vendor's reply">
          <textarea rows={4} maxLength={8000} value={pasted} placeholder="Upload a file or paste the reply here"
                    onChange={(e) => setPasted(e.target.value)} /></Field>
        {can("use_agents") && (
          <button type="button" className="btn s" disabled={reading || !pasted.trim()} onClick={readText}>
            {reading ? "Reading" : "Read with assistant"}</button>)}
          {read && (
            <ul className="rd-n" role="status">
              <li>Filled from the reply. Check every figure before saving.</li>
              {read.problems.map((p) => <li key={p} className="bad">{p}</li>)}
              {read.unmatched.length > 0 && <li className="bad">Not matched to a part: {read.unmatched.join(", ")}</li>}
              {read.lines.some((l) => l.assumed_qty) && <li>Quantity was not stated; the full quantity is assumed.</li>}
            </ul>)}
      </div>
      <label className="chk"><input type="checkbox" checked={declined} onChange={(e) => setDeclined(e.target.checked)} /> The vendor declined to quote</label>
      {!declined && (
        <>
          <div className="olines">
            {mine.map((l) => (
              <div key={l.id} className="oline q3">
                <span><b>{l.name}</b><small>{fmt(l.qty)} {l.uom} needed</small></span>
                <input type="text" inputMode="decimal" aria-label={`Price per unit for ${l.name}`} placeholder="₹ per unit"
                       value={rows[l.id].price} onChange={(e) => set(l.id, "price", e.target.value)} />
                <input type="text" inputMode="numeric" aria-label={`Quantity offered for ${l.name}`} placeholder="Qty"
                       value={rows[l.id].qty} onChange={(e) => set(l.id, "qty", e.target.value)} />
                <input type="text" inputMode="numeric" aria-label={`Lead time in days for ${l.name}`} placeholder="Lead days"
                       value={rows[l.id].lead} onChange={(e) => set(l.id, "lead", e.target.value)} />
              </div>))}
          </div>
          <Field label="Minimum order quantity"><input type="text" inputMode="numeric" value={moq} onChange={(e) => setMoq(e.target.value)} /></Field>
          <Field label="Payment terms"><input type="text" maxLength={120} value={terms} onChange={(e) => setTerms(e.target.value)} /></Field>
          <Field label="Valid until"><input type="date" value={valid} min={today()} onChange={(e) => setValid(e.target.value)} /></Field>
          <Field label="Freight, rupees for the whole quote"><input type="text" inputMode="decimal" placeholder="0" value={freight} onChange={(e) => setFreight(e.target.value)} /></Field>
          <Field label="Tax, percent"><input type="text" inputMode="decimal" placeholder="0" value={tax} onChange={(e) => setTax(e.target.value)} /></Field>
        </>
      )}
    </Modal>
  );
}

function IssueModal({ w, onClose }) {
  const step = useStep();
  const suppliers = [...new Map(w.award.lines.map((l) => [l.supplier_id, l.supplier]))];
  const [days, setDays] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title="Issue purchase orders" onClose={onClose} submitLabel="Issue" busy={busy} error={error}
           onSubmit={async () => {
             const promised = Object.fromEntries(Object.entries(days).filter(([, v]) => v));
             setBusy(true);
             const problem = await step(`/api/purchasing/${w.id}/orders`, { promised }, "Purchase orders issued");
             if (problem) { setError(problem); setBusy(false); } else onClose();
           }}>
      {suppliers.map(([id, name]) => (
        <Field key={id} label={`${name}: promised date`}>
          <input type="date" min={today()} value={days[id] || ""} onChange={(e) => setDays({ ...days, [id]: e.target.value })} /></Field>))}
    </Modal>
  );
}

export function ReceiveModal({ line, po, onClose }) {
  const step = useStep();
  const [accepted, setAccepted] = useState(String(line.remaining));
  const [rejected, setRejected] = useState("0");
  const [reason, setReason] = useState("defective");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title={`Receive ${line.name}`} onClose={onClose} submitLabel="Save receipt" busy={busy} error={error}
           onSubmit={async () => {
             const a = Number(accepted);
             const r = Number(rejected);
             if (!Number.isInteger(a) || !Number.isInteger(r) || a < 0 || r < 0) { setError("Quantities are whole numbers."); return; }
             const body = { accepted: a, rejected: r, note: note.trim() || null };
             if (r > 0) body.reject_reason = reason;
             setBusy(true);
             const problem = await step(`/api/purchasing/po-lines/${line.id}/receive`, body, `${po} receipt saved`);
             if (problem) { setError(problem); setBusy(false); } else onClose();
           }}>
      <p className="mu">{fmt(line.remaining)} still due of {fmt(line.qty)}</p>
      <Field label="Accepted into stock"><input type="text" inputMode="numeric" value={accepted} onChange={(e) => setAccepted(e.target.value)} /></Field>
      <Field label="Rejected"><input type="text" inputMode="numeric" value={rejected} onChange={(e) => setRejected(e.target.value)} /></Field>
      {Number(rejected) > 0 && (
        <Field label="Reason"><select value={reason} onChange={(e) => setReason(e.target.value)}>
          {REASONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>)}
      <Field label="Note"><input type="text" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
    </Modal>
  );
}

function CloseModal({ po, onClose }) {
  const step = useStep();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title={`Close ${po.number} short`} onClose={onClose} submitLabel="Close PO" busy={busy} error={error}
           onSubmit={async () => {
             if (!reason.trim()) { setError("Give a reason."); return; }
             setBusy(true);
             const problem = await step(`/api/purchasing/orders/${po.id}/close`, { reason: reason.trim() }, `${po.number} closed`);
             if (problem) { setError(problem); setBusy(false); } else onClose();
           }}>
      <Field label="Reason"><input type="text" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
    </Modal>
  );
}


/** A drafted email the person copies and sends by hand. */
function Draft({ subject, body, unverified }) {
  const { toast } = useApp();
  const copy = async (text, what) => {
    try { await navigator.clipboard.writeText(text); toast(`${what} copied`); } catch { toast("Copying is not available here. Select the text and copy it."); }
  };
  return (
    <div className="qd">
      {subject && <div className="qd-s"><span>Subject</span><b>{subject}</b></div>}
      <textarea readOnly aria-label="Email" value={body} rows={Math.min(14, body.split("\n").length + 2)} />
      {unverified?.length > 0 && <p className="bad" role="alert">Check these figures, they are not in the data: {unverified.join(", ")}</p>}
      <div className="qd-a" style={{ marginTop: 10 }}>
        {subject && <button type="button" className="btn s" onClick={() => copy(subject, "Subject")}>Copy subject</button>}
        <button type="button" className="btn s p" onClick={() => copy(body, "Email")}>Copy email</button>
      </div>
    </div>
  );
}

export function DraftModal({ title, path, onClose }) {
  const [state, setState] = useState({ data: null, error: "" });
  useEffect(() => {
    let live = true;
    api.post(path, {}).then((data) => live && setState({ data, error: "" }))
      .catch((e) => live && setState({ data: null, error: errorText(e) }));
    return () => { live = false; };
  }, [path]);
  return (
    <div className="pal" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide" role="dialog" aria-modal="true" aria-label={title}>
        <div className="ph"><h2>{title}</h2><button type="button" className="btn s" onClick={onClose}>Close</button></div>
        {state.error ? <p className="bad" role="alert">{state.error}</p>
          : !state.data ? <Empty>Writing</Empty> : <Draft {...state.data} />}
      </div>
    </div>
  );
}

function PlanModal({ w, onClose }) {
  const step = useStep();
  const state = useApi(`/api/purchasing/${w.id}/plan`);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <div className="pal" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide" role="dialog" aria-modal="true" aria-label="Who to ask">
        <div className="ph"><h2>Who to ask</h2><button type="button" className="btn s" onClick={onClose}>Close</button></div>
        <Async state={state}>
          {(p) => {
            const open = p.vendors.filter((v) => !v.already_asked);
            return (
              <>
                <p className="mu">Reply by {dateShort(p.reply_by)}{p.need_by ? ` · needed by ${dateShort(p.need_by)}` : ""}.
                  {p.at_risk && " The need-by date is tight: there may not be time to order."}</p>
                <table className="dense">
                  <thead><tr><th>Vendor</th><th>Parts</th><th className="n">Lead</th><th>Note</th></tr></thead>
                  <tbody>
                    {p.vendors.map((v) => (
                      <tr key={v.supplier_id}><td className="nm"><b>{v.supplier}</b><small>{v.preferred ? "Preferred" : "Alternate"}</small></td>
                        <td className="mu">{v.parts.join(", ")}</td><td className="n">{v.lead_time_days} d</td>
                        <td className="mu">{v.already_asked ? "Already asked" : v.flags.length ? `Flagged ${v.flags.join(", ")}` : ""}</td></tr>))}
                    {p.skipped.map((v) => (
                      <tr key={`s${v.supplier_id}`}><td className="nm mu"><b>{v.supplier}</b></td><td className="mu" colSpan={3}>Left out: {v.reason}</td></tr>))}
                  </tbody>
                </table>
                <div className="lerr" role="alert">{error}</div>
                <div className="modal-foot">
                  <button type="button" className="btn" onClick={onClose}>Close</button>
                  {open.length > 0 && (
                    <button type="button" className="btn p" disabled={busy}
                            onClick={async () => {
                              setBusy(true);
                              for (const v of open) {
                                const problem = await step(`/api/purchasing/${w.id}/rfqs`, { supplier_id: v.supplier_id, reply_by: p.reply_by });
                                if (problem) { setError(problem); setBusy(false); return; }
                              }
                              onClose();
                            }}>Ask {open.length === 1 ? open[0].supplier : `these ${open.length} vendors`}</button>)}
                </div>
              </>);
          }}
        </Async>
      </div>
    </div>
  );
}

// ---------- what happens next, and why this is needed ----------

/** One line that says what happens next and who does it, with the need check when it is yours. */
const TONE = { waiting: "low", send: "r-requested", reply: "r-ordered", working: "r-cancelled",
               stuck: "out", done: "r-received", trial: "r-cancelled", coming: "r-ordered" };

/** The one box saying what happens next, who must do it, and the button for it. */
function NextStep({ w, can, onDrafts }) {
  const step = useStep();
  const { toast } = useApp();
  const [back, setBack] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const now = w.automation?.status;
  if (!w.next && (!now || now.code === "done")) return null;
  const people = w.next?.people?.length ? ` (${w.next.people.join(" or ")})` : "";
  const who = now?.who ? `${now.who}${people}` : w.next ? `${w.next.people.join(" or ")} (${w.next.roles.join(", ")})` : "";
  const waited = w.next?.waiting_days ? ` · waiting ${plural(w.next.waiting_days, "day")}` : "";
  const decide = async (decision) => {
    if (decision === "sent_back" && !note.trim()) { toast("Give a reason"); return; }
    setBusy(true);
    const problem = await step(`/api/purchasing/${w.id}/need-check`, { decision, note: note.trim() || null },
                               decision === "verified" ? "Need verified" : "Sent back");
    if (problem) toast(problem);
    setBusy(false);
  };
  const drafts = (w.automation?.drafts || []).filter((d) => d.state !== "sent" && d.state !== "skipped");
  return (
    <section className={`panel mb next ${now?.code === "stuck" ? "stuck" : ""}`}>
      <div>
        <small className="lab">{now ? <Chip cls={TONE[now.code]} label={now.label} /> : "Next step"}</small>
        <b>{now?.title || w.next?.what}</b>
        <span className="mu">{who}{waited}{w.need_by ? ` · parts needed by ${dateShort(w.need_by)}` : ""}</span>
      </div>
      {!can.verify_need && onDrafts && drafts.length > 0 && (
        <div className="pa"><button type="button" className="btn p" onClick={onDrafts}>Review drafts</button></div>)}
      {can.verify_need && (back ? (
        <div className="pa">
          <input type="text" className="pr" placeholder="Reason" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} aria-label="Reason" />
          <button type="button" className="btn" disabled={busy} onClick={() => decide("sent_back")}>Confirm</button>
          <button type="button" className="btn" onClick={() => setBack(false)}>Cancel</button>
        </div>
      ) : (
        <div className="pa">
          <button type="button" className="btn" disabled={busy} onClick={() => setBack(true)}>Send back</button>
          <button type="button" className="btn p" disabled={busy} onClick={() => decide("verified")}>Verify need</button>
        </div>))}
    </section>
  );
}

function Suggestion({ offer }) {
  if (!offer) return null;
  return (
    <section className="panel mb suggest">
      <div className="ph"><h2>Suggested vendor: {offer.supplier}</h2>
        {offer.origin === "ai" ? <AiChip /> : <span className="aichip plainchip">Suggested</span>}</div>
      <p>{offer.reason}</p>
      <p className="mu">You choose the vendor below. The Purchase Manager approves it.</p>
    </section>
  );
}

/** What has happened on this requisition. Closed until opened. */
function Activity({ rows }) {
  const [shown, setShown] = useState(false);
  if (!rows?.length) return null;
  return (
    <section className="panel mb">
      <div className="ph"><h2>Activity</h2>
        <span className="by"><span className="mu">{plural(rows.length, "step")}</span>
          <button type="button" className="btn s" aria-expanded={shown} onClick={() => setShown(!shown)}>{shown ? "Hide" : "Show"}</button></span></div>
      {shown && (
        <table className="dense"><tbody>
          {rows.map((r, i) => (
            <tr key={`${r.at}-${i}`}><td className="mu c-cr">{dateTime(r.at)}</td><td>{r.what}</td><td className="mu c-by">{r.who || "Automatic"}</td></tr>))}
        </tbody></table>)}
    </section>
  );
}

function UrgencyModal({ w, onClose }) {
  const step = useStep();
  const [level, setLevel] = useState(w.urgency);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title={`Urgency of ${w.number}`} onClose={onClose} submitLabel="Save" busy={busy} error={error}
           onSubmit={async () => {
             if (!reason.trim()) { setError("Say why the urgency changes."); return; }
             setBusy(true);
             const problem = await step(`/api/purchasing/${w.id}/priority`, { level, reason: reason.trim() }, "Urgency saved");
             if (problem) { setError(problem); setBusy(false); } else onClose();
           }}>
      <Field label="Level"><select value={level} onChange={(e) => setLevel(e.target.value)}>
        <option value="normal">Normal</option><option value="urgent">Urgent</option><option value="line_stop">Line stop</option></select></Field>
      <Field label="Reason"><input type="text" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
    </Modal>
  );
}

// ---------- panels ----------

/** A part with a price the vendor has already agreed can go straight to approval. */
function AgreedOffer({ w, can }) {
  const step = useStep();
  const { toast } = useApp();
  const [busy, setBusy] = useState(false);
  const offer = w.agreed;
  if (!offer) return null;
  const buy = async () => {
    setBusy(true);
    const problem = await step(`/api/purchasing/${w.id}/buy-agreed`, {}, "Sent for approval at the agreed price");
    if (problem) toast(problem);
    setBusy(false);
  };
  return (
    <section className="panel mb">
      <div className="ph"><h2>Agreed price</h2>
        {can.buy_agreed && offer.eligible && <button type="button" className="btn p" disabled={busy} onClick={buy}>Buy at agreed price · {rupees(offer.value)}</button>}</div>
      <table className="dense">
        <thead><tr><th>Part</th><th>Vendor</th><th className="n">Price</th><th className="n">Total</th><th className="n c-min">Lead</th><th className="c-min">Valid until</th></tr></thead>
        <tbody>
          {offer.lines.map((l) => (
            <tr key={l.request_line_id}>
              <td className="nm"><b>{l.name}</b><small className="plain">{fmt(l.qty)} units</small></td>
              <td className="nm"><b>{l.supplier}</b><small className="plain">Recorded by {l.recorded_by}, {dateShort(l.recorded_on)}</small></td>
              <td className="n">{rupees(l.unit_price)}</td><td className="n"><b>{rupees(l.total)}</b></td>
              <td className="n c-min">{l.lead_time_days} d</td><td className="c-min">{dateShort(l.valid_until)}</td>
            </tr>))}
        </tbody>
      </table>
      {offer.why_not && <p className="mu why-not">{offer.why_not}</p>}
    </section>
  );
}

function Quotes({ w, can, onAsk, onEmail, onQuote, onPlan, onReminder }) {
  const { can: allowed } = useAuth();
  return (
    <section className="panel mb">
      <div className="ph"><h2>Quotes</h2>
        <span className="by">
          {can.send_rfq && allowed("use_agents") && <button type="button" className="btn s" onClick={onPlan}>Who to ask</button>}
          {can.send_rfq && <button type="button" className="btn s" onClick={onAsk}>Ask a vendor</button>}
        </span></div>
      {w.rfqs.length === 0 ? <Empty>No vendor asked yet</Empty> : (
        <table className="dense">
          <thead><tr><th>Vendor</th><th className="c-cr">Asked</th><th className="c-cr">Reply by</th><th>State</th>
            <th className="c-min">Terms</th><th className="act" /></tr></thead>
          <tbody>
            {w.rfqs.map((r) => (
              <tr key={r.rfq_id}>
                <td className="nm"><b>{r.supplier}</b></td>
                <td className="mu c-cr">{dateShort(r.sent_at)}</td>
                <td className="mu c-cr">{dateShort(r.reply_by)}</td>
                <td><Chip cls={RFQ_STATE[r.state][0]} label={RFQ_STATE[r.state][1]} />
                  {r.state === "waiting" && !r.marked_sent_at && <small className="plain">Email not marked sent</small>}</td>
                <td className="mu c-min">{[r.payment_terms, r.moq ? `MOQ ${fmt(r.moq)}` : null].filter(Boolean).join(" · ") || "–"}</td>
                <td className="act">
                  {allowed("use_agents") && (r.state === "waiting" || r.state === "no_reply") && (
                    <button type="button" className="btn s" onClick={() => onReminder(r)}>Remind</button>)}{" "}
                  {can.send_rfq && <button type="button" className="btn s" onClick={() => onEmail(r)}>Email</button>}{" "}
                  {can.record_quote && <button type="button" className="btn s" onClick={() => onQuote(r)}>{r.quote_id ? "Revise" : "Record quote"}</button>}
                </td>
              </tr>))}
          </tbody>
        </table>)}
    </section>
  );
}

function Comparison({ w, can }) {
  const step = useStep();
  const { toast } = useApp();
  const vendors = [...new Map(w.comparison.flatMap((r) => r.offers.map((o) => [o.supplier_id, o.supplier])))];
  const [picks, setPicks] = useState({});
  const [splits, setSplits] = useState({});  // part id -> {vendor id: quantity}
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  if (vendors.length === 0) return null;
  // starts on the suggested vendor, so the screen does not say one thing and select another
  const suggested = w.automation?.suggestion?.supplier_id;
  const pick = (lineId) => {
    if (picks[lineId] !== undefined) return picks[lineId];
    const offers = w.comparison.find((r) => r.request_line_id === lineId).offers;
    return (offers.find((o) => o.supplier_id === suggested && o.covers_qty) || offers.find((o) => o.cheapest))?.supplier_id;
  };
  const splitSum = (id) => Object.values(splits[id]).reduce((n, v) => n + (Number(v) || 0), 0);
  const chosenTotal = w.comparison.reduce((n, r) => {
    const split = splits[r.request_line_id];
    if (split) return n + r.offers.reduce((m, o) => m + (Number(split[o.supplier_id]) || 0) * o.full_unit, 0);
    const o = r.offers.find((x) => x.supplier_id === pick(r.request_line_id));
    return n + (o ? o.full_total : 0);
  }, 0);
  const toggleSplit = (id) => setSplits((s) => {
    const next = { ...s };
    if (next[id]) delete next[id]; else next[id] = {};
    return next;
  });
  const submit = async () => {
    const choices = {};
    for (const r of w.comparison) {
      const split = splits[r.request_line_id];
      if (split) {
        if (splitSum(r.request_line_id) !== r.qty) { toast(`The split of ${r.name} must add up to ${fmt(r.qty)}`); return; }
        choices[r.request_line_id] = Object.entries(split).filter(([, q]) => Number(q) > 0)
          .map(([supplier, q]) => ({ supplier_id: Number(supplier), qty: Number(q) }));
        continue;
      }
      const s = pick(r.request_line_id);
      if (!s) { toast(`Choose a vendor for ${r.name}`); return; }
      choices[r.request_line_id] = s;
    }
    setBusy(true);
    const problem = await step(`/api/purchasing/${w.id}/award`, { choices, reason: reason.trim() || null }, "Award sent for approval");
    if (problem) toast(problem);
    setBusy(false);
  };
  return (
    <section className="panel mb">
      <div className="ph"><h2>Comparison</h2>
        <span className="by">{w.need_by && <small className="plain">Needed by {dateShort(w.need_by)}</small>}
          </span></div>
      <table className="dense cmp">
        <thead><tr><th>Part</th><th className="n c-min">Last paid</th>
          {vendors.map(([id, name]) => <th key={id}>{name}</th>)}</tr></thead>
        <tbody>
          {w.comparison.map((r) => (
            <tr key={r.request_line_id}>
              <td className="nm"><b>{r.name}</b><small>{fmt(r.qty)} needed</small>
                {can.submit_award && r.offers.length > 1 && (
                  <button type="button" className="btn s" onClick={() => toggleSplit(r.request_line_id)}>
                    {splits[r.request_line_id] ? "One vendor" : "Split"}</button>)}
                {splits[r.request_line_id] && <small className={splitSum(r.request_line_id) === r.qty ? "plain" : "plain due over"}>{fmt(splitSum(r.request_line_id))} of {fmt(r.qty)} split</small>}</td>
              <td className="n mu c-min">{r.last_paid ? `${rupees(r.last_paid.unit_price)}` : "–"}</td>
              {vendors.map(([id]) => {
                const o = r.offers.find((x) => x.supplier_id === id);
                if (!o) return <td key={id} className="mu">–</td>;
                const on = pick(r.request_line_id) === id;
                const cell = (
                  <>
                    <b>{rupees(o.unit_price)}</b> <small>{rupees(o.total)} · {o.lead_time_days} d</small>
                    {o.full_total !== o.total && <small className="plain">Full cost {rupees(o.full_total)} with freight and tax</small>}
                    <span className="cmp-t">
                      {o.cheapest && <Chip cls="ok" label="Lowest" />}
                      {o.in_time === false && <Chip cls="out" label="After need-by" />}
                      {!o.covers_qty && <Chip cls="low" label={`Only ${fmt(o.qty_offered)}`} />}
                    </span>
                  </>);
                return (
                  <td key={id} className={on ? "pick" : ""}>
                    {splits[r.request_line_id] ? (
                      <div className="pk">{cell}
                        <input type="number" min="0" max={o.qty_offered} className="pq" aria-label={`Quantity of ${r.name} from this vendor`} placeholder="Qty"
                               value={splits[r.request_line_id][id] ?? ""}
                               onChange={(e) => setSplits({ ...splits, [r.request_line_id]: { ...splits[r.request_line_id], [id]: e.target.value } })} />
                      </div>)
                    : can.submit_award && o.covers_qty
                      ? <label className="pk"><input type="radio" name={`l${r.request_line_id}`} checked={on}
                                                      onChange={() => setPicks({ ...picks, [r.request_line_id]: id })} />{cell}</label>
                      : <div className="pk">{cell}</div>}
                  </td>);
              })}
            </tr>))}
        </tbody>
      </table>
      {can.submit_award && (
        <div className="pf">
          <input type="text" className="pr" placeholder="Reason, for a split or if not the lowest full cost" maxLength={300} value={reason}
                 onChange={(e) => setReason(e.target.value)} aria-label="Reason" />
          <div className="pa"><b className="num">{rupees(chosenTotal)}</b>
            <button type="button" className="btn p" disabled={busy} onClick={submit}>Send for approval</button></div>
        </div>)}
    </section>
  );
}

function AwardPanel({ w, can }) {
  const step = useStep();
  const { toast } = useApp();
  const [rejecting, setRejecting] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const a = w.award;
  if (!a) return null;
  const decide = async (decision) => {
    if (decision === "rejected" && !note.trim()) { toast("Give a reason"); return; }
    if (decision === "approved" && a.budget.some((b) => b.over) && !note.trim()) { toast("It is over budget. Give the reason for approving it."); return; }
    setBusy(true);
    const problem = await step(`/api/purchasing/awards/${a.id}/decision`,
                               { decision, note: note.trim() || null }, decision === "approved" ? "Award approved" : "Award rejected");
    if (problem) toast(problem);
    setBusy(false);
  };
  const chip = { pending: ["low", "Awaiting approval"], approved: ["ok", "Approved"], rejected: ["out", "Rejected"] }[a.state];
  return (
    <section className="panel mb prop">
      <div className="ph"><div><h2>Award</h2>
        <small className="plain">{rupees(a.value)} · sent by {a.submitted_by} · {dateTime(a.submitted_at)}</small></div>
        <Chip cls={chip[0]} label={chip[1]} /></div>
      <table className="dense">
        <thead><tr><th>Part</th><th>Vendor</th><th className="n">Qty</th><th className="n">Price</th><th className="n">Total</th></tr></thead>
        <tbody>
          {a.lines.map((l) => (
            <tr key={`${l.request_line_id}-${l.supplier_id}`}><td className="nm"><b>{l.name}</b></td><td>{l.supplier}</td>
              <td className="n">{fmt(l.qty)}</td><td className="n">{rupees(l.unit_price)}</td><td className="n"><b>{rupees(l.total)}</b></td></tr>))}
        </tbody>
      </table>
      <BudgetCheck rows={a.budget} />
      {can.approve_award && !rejecting && a.budget.some((b) => b.over) && (
        <input type="text" className="pr over-why" placeholder="Reason for approving over budget" maxLength={300} value={note}
               onChange={(e) => setNote(e.target.value)} aria-label="Reason for approving over budget" />)}
      <div className="pf">
        <small className="plain">
          {a.reason ? `Reason: ${a.reason}` : ""}
          {a.decided_by ? ` ${a.state === "approved" ? "Approved" : "Rejected"} by ${a.decided_by} · ${dateTime(a.decided_at)}${a.decision_note ? ` · ${a.decision_note}` : ""}` : ""}
        </small>
        {can.approve_award && (rejecting ? (
          <div className="pa">
            <input type="text" className="pr" placeholder="Reason" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} aria-label="Reason" />
            <button type="button" className="btn" disabled={busy} onClick={() => decide("rejected")}>Confirm reject</button>
            <button type="button" className="btn" onClick={() => setRejecting(false)}>Cancel</button>
          </div>
        ) : (
          <div className="pa">
            <button type="button" className="btn" disabled={busy} onClick={() => setRejecting(true)}>Reject</button>
            <button type="button" className="btn p" disabled={busy} onClick={() => decide("approved")}>Approve</button>
          </div>))}
      </div>
    </section>
  );
}

function Orders({ w, can, onReceive, onClose, onChase, onSend, onConfirm }) {
  const { can: allowed } = useAuth();
  if (!w.orders.length) return null;
  return (
    <>
      {w.orders.map((po) => (
        <section key={po.id} className="panel mb">
          <div className="ph"><div><h2>{po.number} · {po.supplier}</h2>
            <small className="plain">{rupees(po.value)} · promised {dateShort(po.promised_date)}{po.expected_date !== po.promised_date ? ` · vendor now says ${dateShort(po.expected_date)}` : ""}{po.payment_terms ? ` · ${po.payment_terms}` : ""}</small></div>
            <span className="by">
              {po.closed_short ? <Chip cls="r-cancelled" label="Closed short" />
                : po.complete ? <Chip cls="r-received" label="Complete" />
                  : po.overdue ? <Chip cls="out" label="Overdue" /> : <Chip cls={SEND_STATE[po.send_state][0]} label={SEND_STATE[po.send_state][1]} />}
              {w.need_by && !po.complete && po.expected_date > w.need_by && <Chip cls="out" label="After need-by" />}
              {allowed("manage_rfq") && !po.complete && <button type="button" className={`btn s ${po.send_state === "not_sent" ? "p" : ""}`} onClick={() => onSend(po)}>{po.sent ? "View letter" : "Send to vendor"}</button>}
              {allowed("manage_rfq") && !po.complete && <button type="button" className={`btn s ${po.send_state === "sent" ? "p" : ""}`} onClick={() => onConfirm(po)}>Record delivery date</button>}
              {allowed("use_agents") && po.overdue && <button type="button" className="btn s" onClick={() => onChase(po)}>Chase</button>}
              {can.close_short && !po.complete && <button type="button" className="btn s" onClick={() => onClose(po)}>Close short</button>}
            </span></div>
          <table className="dense">
            <thead><tr><th>Part</th><th className="n">Ordered</th><th className="n">Accepted</th><th className="n c-min">Rejected</th>
              <th className="n">Due</th><th className="n c-min">Price</th><th className="act" /></tr></thead>
            <tbody>
              {po.lines.map((l) => (
                <tr key={l.id}><td className="nm"><b>{l.name}</b><small>{l.code}</small></td>
                  <td className="n">{fmt(l.qty)}</td><td className="n">{fmt(l.accepted)}</td>
                  <td className={`n c-min ${l.rejected ? "due over" : "mu"}`}>{l.rejected ? fmt(l.rejected) : "–"}</td>
                  <td className="n"><b>{l.remaining ? fmt(l.remaining) : "–"}</b></td>
                  <td className="n mu c-min">{rupees(l.unit_price)}</td>
                  <td className="act">{can.receive && !po.complete && l.remaining > 0 && (
                    <button type="button" className="btn s" onClick={() => onReceive(l, po.number)}>Receive</button>)}</td></tr>))}
            </tbody>
          </table>
        </section>))}
    </>
  );
}

export function PurchasingDetail() {
  const { id } = useParams();
  const state = useApi(`/api/purchasing/${id}`);
  const [dialog, setDialog] = useState(null);
  const step = useStep();
  const { toast } = useApp();
  const [picked, setPicked] = useState(null);
  useEffect(() => setPicked(null), [id, state.data?.stage]);
  // drafts and the suggestion are prepared a moment after something is saved: look again
  const looks = useRef(0);
  const auto = state.data?.automation;
  const awaited = auto && (auto.status?.code === "working"
    || (state.data.stage === "to_award" && !auto.suggestion && auto.mode !== "off" && !auto.paused));
  const { reload } = state;
  useEffect(() => { looks.current = 0; }, [id]);
  useEffect(() => {
    if (!awaited || looks.current >= 8) return undefined;
    const timer = setTimeout(() => { looks.current += 1; reload(); }, 3000);
    return () => clearTimeout(timer);
  }, [awaited, state.data, reload]);
  if (state.error?.status === 404) return (<><CrumbLeaf label="Not found" /><Empty>Requisition not found</Empty></>);
  return (
    <Async state={state}>
      {(w) => {
        const can = Object.fromEntries(w.allowed_actions.map((a) => [a, true]));
        const closed = w.stage === "cancelled" || w.stage === "rejected";
        const current = closed ? "request" : phaseOf(w.stage, w.orders);
        const view = picked || current;
        const here = view === current;
        return (
          <>
            <CrumbLeaf label={w.number} />
            <header className="dh3">
              <div><small className="code">Raised by {w.requested_by} · {dateTime(w.created_at)}</small>
                <h2>{w.number}</h2>
                <div className="dsub"><Chip {...stageChip(w.stage)} />
                  {w.urgency !== "normal" && <span title={w.urgency_reason || ""}><Chip {...urgencyChip(w.urgency)} /></span>}
                  <span className="mu">{w.lines.slice(0, 3).map((l) => `${l.name} × ${fmt(l.qty)}`).join(", ")}{w.lines.length > 3 ? ` and ${w.lines.length - 3} more` : ""}{w.need_by ? ` · needed by ${dateShort(w.need_by)}` : ""}</span></div>
                {w.note && <p className="mu" style={{ marginTop: 8 }}>{w.note}</p>}</div>
              <div className="da">
                {can.set_priority && <button type="button" className="btn" onClick={() => setDialog({ kind: "urgency" })}>Change urgency</button>}
                {can.cancel && <button type="button" className="btn d" onClick={() => setDialog({ kind: "cancel" })}>Cancel request</button>}
                {can.issue_po && <button type="button" className="btn p" onClick={() => setDialog({ kind: "issue" })}>Issue purchase orders</button>}
              </div>
            </header>
            {!closed && <section className="panel mb"><StepBar steps={phaseSteps(w)} picked={view} onPick={setPicked} /></section>}
            <MarketWarning itemIds={w.lines.map((l) => l.item_id)} />
            {here && <NextStep w={w} can={can} onDrafts={view === "approve"
                ? () => document.getElementById("enquiries")?.scrollIntoView({ behavior: "smooth" }) : null} />}
            {view === "request" && (
              <>
                <QuantityReason w={w} />
                <section className="panel mb"><div className="ph"><h2>Parts</h2></div>
                  <table className="dense">
                    <thead><tr><th>Part</th><th className="n">Quantity</th><th className="n c-min">On hand</th><th className="c-sup">Approved vendors</th></tr></thead>
                    <tbody>
                      {w.lines.map((l) => (
                        <tr key={l.id}><td className="nm"><b><Link className="et" to={`/stock/${l.item_id}`}>{l.name}</Link></b><small>{l.code}</small></td>
                          <td className="n"><b>{fmt(l.qty)}</b></td><td className="n mu c-min">{fmt(l.on_hand)}</td>
                          <td className="c-sup mu">{l.vendors.map((v) => v.name).join(", ")}</td></tr>))}
                    </tbody>
                  </table></section>
              </>)}
            {view === "approve" && (
              <>
                <QuantityReason w={w} />
                <AgreedOffer w={w} can={can} />
                {w.stage !== "need_check" && <Enquiries w={w} can={can} onAsk={() => setDialog({ kind: "ask" })} onPlan={() => setDialog({ kind: "plan" })} />}
                <Suggestion offer={w.automation?.suggestion} />
                <RequestAlternatives requestId={w.id} />
                {w.stage !== "need_check" && (w.rfqs.length > 0 || !w.automation?.drafts.some((d) => d.kind === "enquiry")) && <Quotes w={w} can={can} onAsk={() => setDialog({ kind: "ask" })}
                    onEmail={(r) => setDialog({ kind: "email", rfq: r })} onQuote={(r) => setDialog({ kind: "quote", rfq: r })}
                    onPlan={() => setDialog({ kind: "plan" })} onReminder={(r) => setDialog({ kind: "reminder", rfq: r })} />}
                {!["need_check", "to_quote", "quoting"].includes(w.stage) && !w.orders.length && <Comparison w={w} can={can} key={`${w.award?.id}-${w.stage}`} />}
                {w.stage === "to_award" && (
                  <Negotiation requestId={w.id} drafted={(w.automation?.drafts || []).filter((d) => d.kind === "counter").map((d) => d.supplier_id)}
                               onReply={can.record_quote ? (v) => setDialog({ kind: "quote", rfq: w.rfqs.find((r) => r.rfq_id === v.rfq_id) }) : null} />)}
                <AwardPanel w={w} can={can} />
              </>)}
            {(view === "order" || view === "receive") && (
              <>
                <Enquiries w={w} can={can} />
                {view === "order" || view === "receive" ? <PoChanges orders={w.orders} /> : null}
                <Orders w={w} can={can} onReceive={(line, po) => setDialog({ kind: "receive", line, po })}
                    onClose={(po) => setDialog({ kind: "close", po })} onChase={(po) => setDialog({ kind: "chase", po })}
                    onSend={(po) => setDialog({ kind: "send", po })} onConfirm={(po) => setDialog({ kind: "confirm", po })} />
              </>)}
            <Activity rows={w.automation?.activity} />
            {dialog?.kind === "send" && <SendPoModal po={w.orders.find((p) => p.id === dialog.po.id)} onClose={() => setDialog(null)} />}
            {dialog?.kind === "confirm" && <ConfirmPoModal po={dialog.po} onClose={() => setDialog(null)} />}
            {dialog?.kind === "cancel" && (
              <Modal title={`Cancel ${w.number}?`} onClose={() => setDialog(null)} submitLabel="Cancel request"
                     onSubmit={async () => {
                       const problem = await step(`/api/requests/${w.id}/cancel`, {}, `${w.number} cancelled`);
                       if (problem) toast(problem); else setDialog(null);
                     }}>
                <p>This requisition will be closed and its parts are no longer counted as on order.</p>
              </Modal>)}
            {dialog?.kind === "ask" && <AskModal w={w} onClose={() => setDialog(null)} />}
            {dialog?.kind === "email" && <EmailModal w={w} rfq={dialog.rfq} onClose={() => setDialog(null)} />}
            {dialog?.kind === "quote" && <QuoteModal w={w} rfq={dialog.rfq} onClose={() => setDialog(null)} />}
            {dialog?.kind === "issue" && <IssueModal w={w} onClose={() => setDialog(null)} />}
            {dialog?.kind === "receive" && <ReceiveModal line={dialog.line} po={dialog.po} onClose={() => setDialog(null)} />}
            {dialog?.kind === "close" && <CloseModal po={dialog.po} onClose={() => setDialog(null)} />}
            {dialog?.kind === "urgency" && <UrgencyModal w={w} onClose={() => setDialog(null)} />}
            {dialog?.kind === "plan" && <PlanModal w={w} onClose={() => setDialog(null)} />}
            {dialog?.kind === "reminder" && <DraftModal title={`Reminder to ${dialog.rfq.supplier}`} path={`/api/purchasing/rfqs/${dialog.rfq.rfq_id}/reminder`} onClose={() => setDialog(null)} />}
            {dialog?.kind === "chase" && <DraftModal title={`Chase ${dialog.po.number}`} path={`/api/purchasing/orders/${dialog.po.id}/chase`} onClose={() => setDialog(null)} />}
          </>
        );
      }}
    </Async>
  );
}

