import { useState } from "react";
import { useAuth } from "../auth";
import { useApi } from "../hooks";
import { api, errorText } from "../lib/api";
import { useApp } from "../state";
import AiChip from "./AiChip";
import AlternativeCard, { RESULT } from "./AlternativeCard";
import { Chip, Field, Modal } from "./ui";

const RULE = { same: "Same as", at_least: "At least", at_most: "At most" };
const BLANK = { name: "", value: "", unit: "", mandatory: true, rule: "same" };

function SpecModal({ itemId, start, onClose }) {
  const { bump, toast } = useApp();
  const [form, setForm] = useState({ ...BLANK, ...start });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  return (
    <Modal title="Specification" onClose={onClose} submitLabel="Save" busy={busy} error={error}
           onSubmit={async () => {
             setBusy(true);
             try {
               await api.post(`/api/alternatives/parts/${itemId}/specs`, form);
               toast("Specification saved"); bump(); onClose();
             } catch (e) { setError(errorText(e)); setBusy(false); }
           }}>
      <Field label="Name"><input type="text" maxLength={60} value={form.name} onChange={set("name")} /></Field>
      <Field label="Value"><input type="text" maxLength={80} value={form.value} onChange={set("value")} /></Field>
      <Field label="Unit"><input type="text" maxLength={20} value={form.unit} onChange={set("unit")} /></Field>
      <Field label="An alternative must be"><select value={form.rule} onChange={set("rule")}>
        {Object.entries(RULE).map(([k, v]) => <option key={k} value={k}>{v} this value</option>)}</select></Field>
      <label className="chk"><input type="checkbox" checked={form.mandatory} onChange={set("mandatory")} /> Mandatory</label>
    </Modal>
  );
}

function DatasheetModal({ itemId, onClose, onPick }) {
  const { bump, toast } = useApp();
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [found, setFound] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const upload = async (file) => {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    try {
      const r = await api.post("/api/alternatives/upload", form);
      setText(r.text); setTitle(r.filename); setFound(null); setError("");
    } catch (e) { setError(errorText(e)); }
  };
  const read = async () => {
    setBusy(true); setError("");
    try { setFound((await api.post("/api/alternatives/read", { text })).specs); } catch (e) { setError(errorText(e)); }
    setBusy(false);
  };
  return (
    <Modal title="Add a datasheet" onClose={onClose} submitLabel="Keep datasheet" busy={busy} error={error}
           onSubmit={async () => {
             setBusy(true);
             try {
               await api.post(`/api/alternatives/parts/${itemId}/documents`, { title, text });
               toast("Datasheet kept"); bump(); onClose();
             } catch (e) { setError(errorText(e)); setBusy(false); }
           }}>
      <Field label="File (.pdf, .eml or .txt)"><input type="file" accept=".pdf,.eml,.txt" onChange={(e) => upload(e.target.files[0])} /></Field>
      <Field label="Title"><input type="text" maxLength={160} value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
      <Field label="Text"><textarea rows={6} maxLength={20000} value={text} onChange={(e) => { setText(e.target.value); setFound(null); }} /></Field>
      <button type="button" className="btn s" disabled={busy || !text.trim()} onClick={read}>Read specifications</button>
      {found && (found.length === 0 ? <p className="mu">No specification found. Type them in.</p> : (
        <div>
          <p><AiChip /> <span className="mu">Check each value against the datasheet before saving it.</span></p>
          {found.map((s) => (
            <div key={s.name} className="orow plainrow"><span className="an"><b>{s.name}</b><small className="plain">{s.value} {s.unit}</small></span>
              <button type="button" className="btn s" onClick={() => onPick(s)}>Check and add</button></div>))}
        </div>))}
    </Modal>
  );
}

function ProposeModal({ itemId, candidate, onClose }) {
  const { bump, toast } = useApp();
  const used = useApi(`/api/bom/used-in/${itemId}`);
  const products = used.data?.products || [];
  const [product, setProduct] = useState("");
  const [conditions, setConditions] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title={`Propose ${candidate.name}`} onClose={onClose} submitLabel="Send for approval" busy={busy} error={error}
           onSubmit={async () => {
             setBusy(true);
             try {
               await api.post("/api/alternatives", { item_id: Number(itemId), alternative_id: candidate.item_id,
                                                     product_id: Number(product || products[0]?.id), conditions: conditions || null });
               toast("Sent to Engineering and Quality"); bump(); onClose();
             } catch (e) { setError(errorText(e)); setBusy(false); }
           }}>
      <Field label="For which product"><select value={product} onChange={(e) => setProduct(e.target.value)}>
        {products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
      <Field label="Conditions of use"><input type="text" maxLength={300} placeholder="Optional" value={conditions} onChange={(e) => setConditions(e.target.value)} /></Field>
    </Modal>
  );
}

/** On a part's page: what it must be, what could replace it, and what is approved. */
export default function PartAlternatives({ item }) {
  const { can } = useAuth();
  const state = useApi(`/api/alternatives/parts/${item.id}`);
  const [dialog, setDialog] = useState(null);
  const data = state.data;
  if (!data) return null;
  const edits = can("manage_specs");
  if (!edits && !data.specs.length && !data.alternatives.length) return null;
  return (
    <section className="panel mb">
      <div className="ph"><h2>Specifications and alternatives</h2>
        {edits && <span className="by">
          <button type="button" className="btn s" onClick={() => setDialog({ kind: "sheet" })}>Add datasheet</button>
          <button type="button" className="btn s" onClick={() => setDialog({ kind: "spec" })}>Add specification</button></span>}</div>
      {data.specs.length === 0 ? <p className="mu">No specifications recorded. Alternatives cannot be compared without them.</p> : (
        <table className="dense">
          <thead><tr><th>Specification</th><th>Value</th><th>Alternative must be</th><th>Mandatory</th><th className="act" /></tr></thead>
          <tbody>
            {data.specs.map((s) => (
              <tr key={s.name}><td className="nm"><b>{s.name}</b></td><td>{s.value} {s.unit}</td><td className="mu">{RULE[s.rule]}</td>
                <td className="mu">{s.mandatory ? "Yes" : "No"}</td>
                <td className="act">{edits && <button type="button" className="btn s" onClick={() => setDialog({ kind: "spec", start: s })}>Change</button>}</td></tr>))}
          </tbody>
        </table>)}
      {data.documents.length > 0 && data.documents.map((d) => (
        <details key={d.id}><summary>{d.title} <span className="mu">added by {d.by}</span></summary><pre className="doc">{d.text}</pre></details>))}
      {data.candidates.some((c) => c.verdict !== "fails") && (
        <>
          <h3 className="sub">Parts that could be proposed</h3>
          {data.candidates.filter((c) => c.verdict !== "fails").map((c) => (
            <div key={c.item_id} className="orow plainrow">
              <span className="an"><b>{c.name}</b><small className="plain">{c.code} · {c.rows.filter((r) => r.result === "meets").length} of {c.rows.length} specifications met</small></span>
              <span className="pa"><Chip cls={RESULT[c.verdict][0]} label={c.verdict === "unknown" ? "Something unknown" : "All met"} />
                {edits && <button type="button" className="btn s" onClick={() => setDialog({ kind: "propose", candidate: c })}>Propose</button>}</span>
            </div>))}
        </>)}
      {data.rejected > 0 && <p className="mu">{data.rejected} other {data.rejected === 1 ? "part was" : "parts were"} rejected: a mandatory specification fails.</p>}
      {data.alternatives.length > 0 && (
        <>
          <h3 className="sub">Alternative records</h3>
          {data.alternatives.map((a) => <AlternativeCard key={a.id} a={a} />)}
        </>)}
      {dialog?.kind === "spec" && <SpecModal itemId={item.id} start={dialog.start} onClose={() => setDialog(null)} />}
      {dialog?.kind === "sheet" && <DatasheetModal itemId={item.id} onClose={() => setDialog(null)}
                                                   onPick={(s) => setDialog({ kind: "spec", start: s })} />}
      {dialog?.kind === "propose" && <ProposeModal itemId={item.id} candidate={dialog.candidate} onClose={() => setDialog(null)} />}
    </section>
  );
}
