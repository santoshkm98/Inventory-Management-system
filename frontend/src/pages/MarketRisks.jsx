import { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth";
import AiChip from "../components/AiChip";
import { Async, Chip, Empty, Field, Modal, Seg } from "../components/ui";
import { useApi } from "../hooks";
import { api, errorText } from "../lib/api";
import { dateShort, dateTime, fmt, plural, rupees } from "../lib/format";
import { useApp } from "../state";

const LEVEL = { high: ["out", "High risk"], possible: ["low", "Possible risk"], watch: ["r-cancelled", "Watch only"] };
const STATUS = {
  official: ["ok", "Official notice"], supported: ["ok", "Supported by more than one publisher"],
  single: ["low", "Single report"], forecast: ["low", "Forecast"],
  conflicting: ["out", "Reports conflict"], unverified: ["r-cancelled", "Unverified"],
};
const SHOW = { open: (n) => !n.review, official: (n) => !n.review && n.official, done: (n) => Boolean(n.review) };

// only ever link to a secure web address
const safe = (url) => (url.startsWith("https://") ? url : undefined);

function MaterialModal({ part, materials, onClose }) {
  const { bump, toast } = useApp();
  const [material, setMaterial] = useState(part.material || materials[0]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title={`What is ${part.name} made of?`} onClose={onClose} submitLabel="Confirm material" busy={busy} error={error}
           onSubmit={async () => {
             setBusy(true);
             try {
               await api.post(`/api/market/parts/${part.item_id}/material`, { material });
               toast("Material confirmed"); bump(); onClose();
             } catch (e) { setError(errorText(e)); setBusy(false); }
           }}>
      <Field label="Material"><select value={material} onChange={(e) => setMaterial(e.target.value)}>
        {materials.map((m) => <option key={m} value={m}>{m}</option>)}</select></Field>
    </Modal>
  );
}

function Parts({ data }) {
  const { can } = useAuth();
  const [editing, setEditing] = useState(null);
  return (
    <section className="panel mb">
      <div className="ph"><h2>Watched parts</h2>
        <span className="mu">{data.parts[0]?.chosen_by === "settings" ? "Chosen in settings" : "Chosen automatically"}</span></div>
      <table className="dense">
        <thead><tr><th>Part</th><th>Material</th><th className="n">On hand</th><th className="n">Needed</th><th className="n">Short</th>
          <th className="n">On order</th><th className="n">Money at stake</th></tr></thead>
        <tbody>
          {data.parts.map((p) => (
            <tr key={p.item_id}>
              <td className="nm"><b><Link className="et" to={`/stock/${p.item_id}`}>{p.name}</Link></b><small>{p.code}</small></td>
              <td className="nm"><b>{p.material || "Not known"}</b>
                <small className="plain">{p.confirmed_by ? `Confirmed by ${p.confirmed_by}` : "Possible match, from the name"}</small>
                {can("manage_market") && <button type="button" className="btn s" onClick={() => setEditing(p)}>{p.confirmed_by ? "Change" : "Confirm"}</button>}</td>
              <td className="n">{fmt(p.figures.on_hand)}</td>
              <td className="n nm">{fmt(p.figures.needed)}<small className="plain">by {dateShort(p.figures.until)}</small></td>
              <td className={`n ${p.figures.short ? "due over" : "mu"}`}>{p.figures.short ? fmt(p.figures.short) : "–"}</td>
              <td className="n">{p.figures.ordered ? fmt(p.figures.ordered) : "–"}</td>
              <td className="n"><b>{rupees(p.figures.at_stake)}</b></td>
            </tr>))}
        </tbody>
      </table>
      {editing && <MaterialModal part={editing} materials={data.materials} onClose={() => setEditing(null)} />}
    </section>
  );
}

function Impact({ part }) {
  const f = part.figures;
  return (
    <div className="mk-part">
      <p><b><Link className="et" to={`/stock/${part.item_id}`}>{part.name}</Link></b> <span className="mu">{part.confirmed_by ? "material confirmed" : "possible match"}</span></p>
      <table className="dense">
        <tbody>
          <tr><td>Used in</td><td>{f.products.length ? `${f.products.slice(0, 4).join(", ")}${f.products.length > 4 ? ` and ${f.products.length - 4} more` : ""}` : "No product"}</td></tr>
          <tr><td>Customer orders needing it by {dateShort(f.until)}</td>
            <td>{f.orders.length ? <>{f.orders.slice(0, 4).map((o) => <Link key={o.id} className="code" to={`/orders/${o.id}`}>{o.number} </Link>)}{f.orders.length > 4 ? `and ${f.orders.length - 4} more` : ""}</> : "None"}</td></tr>
          <tr><td>Open purchase orders</td>
            <td>{f.open_orders.length ? f.open_orders.map((o) => <span key={o.number}><Link className="code" to={`/purchasing/${o.request_id}`}>{o.number}</Link> {fmt(o.qty)}{o.value !== null ? `, ${rupees(o.value)}` : ""}, expected {dateShort(o.expected)}; </span>) : "None"}</td></tr>
          <tr><td>Money at stake</td><td><b>{rupees(f.at_stake)}</b> <span className="mu">= {rupees(f.on_order_value)} on order + {f.to_order_value === null ? "no last price for what is still to order" : `${rupees(f.to_order_value)} for ${fmt(f.to_order_qty)} still to order, at the last price paid`}</span></td></tr>
        </tbody>
      </table>
    </div>
  );
}

function Notice({ n }) {
  const { can } = useAuth();
  const { bump, toast } = useApp();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const review = async (decision) => {
    if (decision === "dismissed" && !note.trim()) { toast("Say why it does not apply"); return; }
    try {
      await api.post(`/api/market/notices/${n.id}/review`, { decision, note: note.trim() || null });
      toast(decision === "reviewed" ? "Marked reviewed" : "Dismissed");
    } catch (e) { toast(errorText(e)); }
    bump();
  };
  return (
    <section className={`panel mb mk ${n.level}`}>
      <div className="mk-head">
        <Chip cls={LEVEL[n.level][0]} label={LEVEL[n.level][1]} />
        <Chip cls={STATUS[n.status][0]} label={STATUS[n.status][1]} />
        <span className="mu">{n.risk} · {n.material}</span>
      </div>
      <h2 className="mk-title">{n.title}</h2>
      <p className="mu">{n.publisher}{n.official ? " (official)" : ""}{n.jurisdiction ? ` · ${n.jurisdiction}` : ""} · published {dateShort(n.published)}</p>
      {n.summary && <p><AiChip /> {n.summary}</p>}
      <p className="lab mk-lab">{n.evidence === "text" ? "The source says" : "Headline only; the text could not be read"}</p>
      <blockquote>{n.quote}</blockquote>
      <p>{safe(n.url) && <a className="btn s" href={safe(n.url)} target="_blank" rel="noopener noreferrer">Open original source ↗</a>}
        <span className="mu"> The link shows where this came from. It does not prove it is true.</span></p>
      <div className="mk-facts">
        <div><span className="lab">{n.level === "watch" ? "Value of matching parts" : "Money at stake"}</span><b>{rupees(n.at_stake)}</b></div>
        <div><span className="lab">Extra cost</span><b>Cannot estimate</b></div>
        <div><span className="lab">Confidence</span><b>{n.confidence}</b></div>
        <div className="wide"><span className="lab">Next step</span><b>{n.advice}</b></div>
      </div>
      <button type="button" className="btn s" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide details" : `Why, assumptions and ${plural(n.parts.length, "affected part")}`}</button>
      {open && (
        <div className="mk-more">
          <p className="lab">Why this status and confidence</p>
          <ul>{n.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          <p className="lab">Assumptions</p>
          <ul>{n.assumptions.map((r) => <li key={r}>{r}</li>)}</ul>
          <p className="mu">Money at stake is the value on order and still to be ordered. It is not a loss. No price series is connected, so extra cost is not estimated.</p>
          {n.parts.map((p) => <Impact key={p.item_id} part={p} />)}
        </div>)}
      {n.review
        ? <p className="mu">{n.review.decision === "reviewed" ? "Reviewed" : "Dismissed"} by {n.review.by}, {dateTime(n.review.at)}{n.review.note ? ` · ${n.review.note}` : ""}</p>
        : can("manage_market") && (
          <div className="alt-act">
            <input type="text" className="pr" maxLength={300} placeholder="Note, needed to dismiss" value={note} onChange={(e) => setNote(e.target.value)} aria-label="Note" />
            <button type="button" className="btn s" onClick={() => review("dismissed")}>Dismiss</button>
            <button type="button" className="btn s p" onClick={() => review("reviewed")}>Mark reviewed</button>
          </div>)}
    </section>
  );
}

/** Real notices about what a few watched parts are made of, and what they could touch. */
export default function MarketRisks() {
  const { can } = useAuth();
  const { bump, toast } = useApp();
  const state = useApi("/api/market");
  const [show, setShow] = useState("open");
  const [checking, setChecking] = useState(false);
  const check = async () => {
    setChecking(true);
    try {
      const r = await api.post("/api/market/check", {});
      toast(r.kept ? `${plural(r.kept, "new notice")}` : "No new notice about these materials");
    } catch (e) { toast(errorText(e)); }
    setChecking(false);
    bump();
  };
  return (
    <Async state={state}>
      {(data) => {
        const rows = data.notices.filter(SHOW[show]);
        const last = data.last_check;
        const failed = last ? last.results.filter((r) => !r.ok) : [];
        return (
          <>
            <section className="panel mb">
              <div className="ph"><h2>Sources</h2>
                <span className="by">
                  <span className="mu">{last ? `Last checked ${dateTime(last.at)}` : "Not checked yet"}{data.daily ? " · checks daily" : ""}</span>
                  {can("manage_market") && <button type="button" className="btn s p" disabled={checking} onClick={check}>{checking ? "Checking, about a minute" : "Check now"}</button>}
                </span></div>
              {last && (
                <table className="dense"><tbody>
                  {last.results.map((r) => (
                    <tr key={r.source}><td>{r.source}</td><td><Chip cls={r.ok ? "ok" : "out"} label={r.ok ? "Read" : "Not read"} /></td><td className="mu">{r.detail}</td></tr>))}
                </tbody></table>)}
              {failed.length > 0 && <p className="note-line">{plural(failed.length, "source")} could not be read, so something may be missing.</p>}
              <p className="mu">Real sources only. Only material names are searched for; nothing about your company, parts or vendors is sent.{data.news ? " News results are published reports, not official notices." : " Official sources only."}</p>
            </section>
            <Parts data={data} />
            <div className="toolbar">
              <Seg label="Show" value={show} onChange={setShow} options={[
                ["open", "To review", data.notices.filter(SHOW.open).length],
                ["official", "Official only", data.notices.filter(SHOW.official).length],
                ["done", "Reviewed", data.notices.filter(SHOW.done).length]]} />
            </div>
            {rows.length === 0
              ? <section className="panel"><Empty>{last ? "No notice found about these materials. That does not mean there is no risk." : "Press Check now to read the sources."}</Empty></section>
              : rows.map((n) => <Notice key={n.id} n={n} />)}
          </>);
      }}
    </Async>
  );
}
