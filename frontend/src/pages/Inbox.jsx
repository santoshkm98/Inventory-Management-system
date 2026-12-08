import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useAuth } from "../auth";
import SlipList, { slipTitle } from "../components/SlipList";
import { Async, Chip, Empty, Field, Modal } from "../components/ui";
import { useApi, useDebounced } from "../hooks";
import { api, errorText } from "../lib/api";
import { dateShort, dateTime, plural } from "../lib/format";
import { inboxChip, kindText, KINDS, orderChange, quoteChange, startKind, startRows } from "../lib/inbox";
import { useApp } from "../state";

const today = () => new Date(Date.now() + 5.5 * 3600 * 1000).toISOString().slice(0, 10);
const openStatus = (s) => s === "new" || s === "to_decide";

function PasteModal({ onClose, onAdded }) {
  const [sender, setSender] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title="Paste a message" onClose={onClose} submitLabel="Add" busy={busy} error={error}
           onSubmit={async () => {
             if (!body.trim()) { setError("Paste the message."); return; }
             setBusy(true);
             try { onAdded(await api.post("/api/inbox", { sender, subject, body })); onClose(); }
             catch (e) { setError(errorText(e)); setBusy(false); }
           }}>
      <Field label="From"><input type="text" maxLength={300} value={sender} onChange={(e) => setSender(e.target.value)} /></Field>
      <Field label="Subject"><input type="text" maxLength={300} value={subject} onChange={(e) => setSubject(e.target.value)} /></Field>
      <Field label="Message"><textarea rows={8} maxLength={8000} value={body} onChange={(e) => setBody(e.target.value)} /></Field>
    </Modal>
  );
}

/** A confirmation or change to a purchase order, with what accepting it would do. */
function OrderForm({ message, onDone }) {
  const { bump, toast } = useApp();
  const { proposal, match } = message;
  const [poId, setPoId] = useState((proposal?.po_id ?? match.po_id) || null);
  const lines = useApi(`/api/inbox/orders/${poId}/lines`, undefined, Boolean(poId));
  const [rows, setRows] = useState(null);
  const [reference, setReference] = useState(proposal?.reference || "");
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const loaded = poId && lines.data && !lines.loading ? lines.data : null;

  useEffect(() => { setRows(null); setPreview(null); setError(""); }, [poId]);
  useEffect(() => {
    if (loaded && !rows) setRows(startRows(loaded, proposal, poId));
  }, [loaded, rows, proposal, poId]);

  const built = loaded && rows ? orderChange(poId, loaded, rows, reference) : {};
  const wanted = useDebounced(built.body ? JSON.stringify(built.body) : "", 300);
  useEffect(() => {
    if (!wanted) { setPreview(null); return undefined; }
    let live = true;
    api.post(`/api/inbox/${message.id}/preview`, JSON.parse(wanted))
      .then((r) => { if (live) { setPreview(r.slipped); setError(""); } })
      .catch((e) => { if (live) { setPreview(null); setError(errorText(e)); } });
    return () => { live = false; };
  }, [wanted, message.id]);

  const accept = async () => {
    if (!built.body) { setError(built.error || "Choose the purchase order."); return; }
    setBusy(true);
    try {
      const r = await api.post(`/api/inbox/${message.id}/apply`, built.body);
      toast("Confirmation recorded");
      onDone(r.slipped);
      bump();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  return (
    <>
      <Field label="Purchase order">
        <select value={poId || ""} onChange={(e) => setPoId(Number(e.target.value) || null)}>
          <option value="">Choose</option>
          {match.po_choices.map((p) => <option key={p.id} value={p.id}>{p.number} · {p.supplier}</option>)}
        </select></Field>
      {loaded && rows && loaded.map((l) => (
        <div key={l.po_line_id} className="oline c3">
          <span><b>{l.name}</b><small>{l.ordered.toLocaleString("en-IN")} ordered · now due {dateShort(l.current_date)}</small></span>
          <input type="text" inputMode="numeric" aria-label={`Total quantity for ${l.name}`} value={rows[l.po_line_id]?.qty ?? ""}
                 onChange={(e) => setRows({ ...rows, [l.po_line_id]: { ...rows[l.po_line_id], qty: e.target.value } })} />
          <input type="date" min={today()} aria-label={`Delivery date for ${l.name}`} value={rows[l.po_line_id]?.date ?? ""}
                 onChange={(e) => setRows({ ...rows, [l.po_line_id]: { ...rows[l.po_line_id], date: e.target.value } })} />
        </div>))}
      {poId && <Field label="Vendor's reference"><input type="text" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} /></Field>}
      {preview && (
        <div className="effect" role="status">
          <b>{preview.length ? `If accepted, ${slipTitle(preview.length)} worse off` : "No customer order gets worse"}</b>
          <SlipList rows={preview} />
        </div>)}
      <div className="lerr" role="alert">{error}</div>
      <Decide message={message} busy={busy} onAccept={accept} onDone={onDone} />
    </>
  );
}

/** A vendor's price, or their refusal, for a quote request. */
function QuoteForm({ message, declined, onDone }) {
  const { bump, toast } = useApp();
  const { proposal, match } = message;
  const [rfqId, setRfqId] = useState((proposal?.rfq_id ?? match.rfq_id) || null);
  const choice = match.rfq_choices.find((r) => r.id === rfqId);
  const work = useApi(`/api/purchasing/${choice?.request_id}`, undefined, Boolean(choice));
  const parts = choice && work.data && !work.loading ? work.data.lines : null;
  const [rows, setRows] = useState({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const read = proposal && proposal.rfq_id === rfqId ? proposal : null;
  const rowOf = (part) => {
    if (rows[part.id]) return rows[part.id];
    const found = read?.lines?.find((l) => l.request_line_id === part.id);
    return { price: found ? String(found.unit_price) : "", qty: String(found?.qty_offered ?? part.qty),
             lead: found?.lead_time_days == null ? "" : String(found.lead_time_days) };
  };
  const set = (part, key, value) => setRows({ ...rows, [part.id]: { ...rowOf(part), [key]: value } });
  const extra = { moq: read?.moq, payment_terms: read?.payment_terms, valid_until: read?.valid_until };

  const accept = async () => {
    let body = { rfq_id: rfqId, declined: true };
    if (!declined) {
      const built = quoteChange(rfqId, parts || [], Object.fromEntries((parts || []).map((p) => [p.id, rowOf(p)])), extra);
      if (!built.body) { setError(built.error); return; }
      body = built.body;
    } else if (!rfqId) { setError("Choose the quote request."); return; }
    setBusy(true);
    try {
      await api.post(`/api/inbox/${message.id}/apply`, body);
      toast(declined ? "Decline recorded" : "Quote recorded");
      onDone(null);
      bump();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  return (
    <>
      <Field label="Quote request">
        <select value={rfqId || ""} onChange={(e) => { setRfqId(Number(e.target.value) || null); setRows({}); }}>
          <option value="">Choose</option>
          {match.rfq_choices.map((r) => <option key={r.id} value={r.id}>{r.number} · {match.vendor}</option>)}
        </select></Field>
      {!declined && parts && parts.map((p) => (
        <div key={p.id} className="oline q3">
          <span><b>{p.name}</b><small>{p.qty.toLocaleString("en-IN")} {p.uom} needed</small></span>
          <input type="text" inputMode="decimal" placeholder="₹ per unit" aria-label={`Price per unit for ${p.name}`} value={rowOf(p).price} onChange={(e) => set(p, "price", e.target.value)} />
          <input type="text" inputMode="numeric" placeholder="Qty" aria-label={`Quantity offered for ${p.name}`} value={rowOf(p).qty} onChange={(e) => set(p, "qty", e.target.value)} />
          <input type="text" inputMode="numeric" placeholder="Lead days" aria-label={`Lead time in days for ${p.name}`} value={rowOf(p).lead} onChange={(e) => set(p, "lead", e.target.value)} />
        </div>))}
      {!declined && read && (extra.moq || extra.payment_terms || extra.valid_until) && (
        <p className="mu">{[extra.moq && `Minimum ${extra.moq}`, extra.payment_terms, extra.valid_until && `Valid to ${dateShort(extra.valid_until)}`].filter(Boolean).join(" · ")}</p>)}
      <div className="lerr" role="alert">{error}</div>
      <Decide message={message} busy={busy} onAccept={accept} onDone={onDone} />
    </>
  );
}

function Decide({ message, busy, onAccept, onDone }) {
  const { bump, toast } = useApp();
  const dismiss = async () => {
    try {
      await api.post(`/api/inbox/${message.id}/dismiss`, {});
      toast("Dismissed");
      onDone(null);
      bump();
    } catch (e) {
      toast(errorText(e));
    }
  };
  return (
    <div className="modal-foot">
      <button type="button" className="btn" onClick={dismiss}>Dismiss</button>
      {onAccept && <button type="button" className="btn p" disabled={busy} onClick={onAccept}>Accept</button>}
    </div>
  );
}

function Detail({ id, assistant, accepted, onAccepted }) {
  const { can } = useAuth();
  const { bump } = useApp();
  const state = useApi(`/api/inbox/${id}`);
  const [kind, setKind] = useState(null);
  const [reading, setReading] = useState(false);
  const [problem, setProblem] = useState("");
  const buyer = can("manage_rfq");

  const read = async () => {
    setReading(true);
    setProblem("");
    try { await api.post(`/api/inbox/${id}/read`, {}); setKind(null); bump(); }
    catch (e) { setProblem(errorText(e)); }
    finally { setReading(false); }
  };

  if (state.data && state.data.id !== id) return <section className="panel"><Empty>Loading</Empty></section>;
  return (
    <Async state={state}>
      {(m) => {
        const open = openStatus(m.status);
        const chosen = kind || startKind(m.proposal, m.match);
        const warnings = m.proposal?.warnings || m.match.warnings;
        const done = (slipped) => onAccepted(slipped);
        return (
          <section className="panel msg">
            <div className="ph"><h2>{m.subject || "No subject"}</h2><Chip {...inboxChip(m.status)} /></div>
            <p className="mu">{m.sender || "Sender not given"} · added {dateTime(m.created_at)}{m.file_name ? ` · ${m.file_name}` : ""}</p>
            <pre className="mail">{m.body}</pre>
            {open && warnings.length > 0 && <ul className="warns" aria-label="Check before accepting">{warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
            {m.proposal?.summary && <p className="said"><small>Assistant</small> {m.proposal.summary}</p>}
            {!open && m.outcome && <p><b>{m.outcome.summary}</b> <span className="mu">· {m.outcome.user}, {dateTime(m.outcome.created_at)}</span></p>}
            {accepted?.id === m.id && accepted.slipped && (
              <div className="effect" role="status">
                <b>{accepted.slipped.length ? `${slipTitle(accepted.slipped.length)} now worse off` : "No customer order is worse off"}</b>
                <SlipList rows={accepted.slipped} />
              </div>)}
            {open && buyer && (
              <div className="form">
                {assistant && (
                  <div><button type="button" className={`btn s ${m.status === "new" ? "p" : ""}`} disabled={reading} onClick={read}>
                    {reading ? "Reading" : m.status === "new" ? "Read with assistant" : "Read again"}</button></div>)}
                {problem && <p className="bad" role="alert">{problem}</p>}
                <Field label="This message is">
                  <select value={chosen} onChange={(e) => setKind(e.target.value)}>
                    {KINDS.map(([k, text]) => <option key={k} value={k}>{text}</option>)}</select></Field>
                {chosen === "order_update" && <OrderForm key={`${m.id}-${m.status}`} message={m} onDone={done} />}
                {(chosen === "quote" || chosen === "decline") && <QuoteForm key={`${m.id}-${m.status}-${chosen}`} message={m} declined={chosen === "decline"} onDone={done} />}
                {chosen === "other" && <Decide message={m} onDone={done} />}
              </div>)}
          </section>
        );
      }}
    </Async>
  );
}

export default function Inbox() {
  const { can } = useAuth();
  const { bump, toast } = useApp();
  const [params, setParams] = useSearchParams();
  const list = useApi("/api/inbox");
  const [pasting, setPasting] = useState(false);
  const [progress, setProgress] = useState("");
  const [accepted, setAccepted] = useState(null);
  const rows = list.data?.rows || [];
  const selected = Number(params.get("m")) || rows.find((r) => openStatus(r.status))?.id || rows[0]?.id || null;
  const select = (id) => setParams({ m: String(id) }, { replace: true });
  const fresh = rows.filter((r) => r.status === "new");
  const canRead = can("use_agents") && can("manage_rfq");

  const upload = async (input) => {
    if (!input.files.length) return;
    const form = new FormData();
    for (const file of input.files) form.append("files", file);
    input.value = "";
    try {
      const r = await api.post("/api/inbox/upload", form);
      toast(`${plural(r.added, "message")} added${r.refused.length ? `. Not added: ${r.refused.map((f) => f.file).join(", ")}` : ""}`);
      setParams({}, { replace: true });
      bump();
    } catch (e) {
      toast(errorText(e));
    }
  };

  // one at a time, so a busy model is never flooded and a failure stops the run
  const readAll = async () => {
    const queue = [...fresh].reverse();
    for (let i = 0; i < queue.length; i += 1) {
      setProgress(`Reading ${i + 1} of ${queue.length}`);
      try { await api.post(`/api/inbox/${queue[i].id}/read`, {}); }
      catch (e) { toast(errorText(e)); break; }
      bump();
    }
    setProgress("");
  };

  return (
    <>
      {can("manage_rfq") && (
        <div className="toolbar">
          <label className="btn p">Add files
            <input type="file" multiple accept=".eml,.txt,.pdf" className="sr" onChange={(e) => upload(e.target)} /></label>
          <button type="button" className="btn" onClick={() => setPasting(true)}>Paste a message</button>
          {canRead && fresh.length > 0 && (
            <button type="button" className="btn" disabled={Boolean(progress)} onClick={readAll}>
              {progress || `Read ${plural(fresh.length, "new message")}`}</button>)}
        </div>)}
      <Async state={list}>
        {() => rows.length === 0 ? <section className="panel"><Empty>No vendor messages</Empty></section> : (
          <div className="grid">
            <section className="panel flush s4 mlist" aria-label="Messages">
              {rows.map((r) => (
                <button key={r.id} type="button" className="mrow" aria-current={r.id === selected ? "true" : undefined} onClick={() => select(r.id)}>
                  <span className="mrow-t"><b>{r.vendor || r.sender || "Unknown sender"}</b><Chip {...inboxChip(r.status)} /></span>
                  <span>{r.subject || r.file_name || "No subject"}</span>
                  <small>{[r.po_number, kindText(r.kind), r.warnings ? plural(r.warnings, "warning") : null, r.outcome?.summary].filter(Boolean).join(" · ")}</small>
                </button>))}
            </section>
            <div className="s8">
              {selected && <Detail key={selected} id={selected} assistant={canRead} accepted={accepted}
                                   onAccepted={(slipped) => { setAccepted({ id: selected, slipped }); select(selected); }} />}
            </div>
          </div>)}
      </Async>
      {pasting && <PasteModal onClose={() => setPasting(false)} onAdded={(m) => { select(m.id); bump(); }} />}
    </>
  );
}
