import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth";
import { Async, Can, Chip, Empty, Field, Modal, Pager, Seg } from "../components/ui";
import { Icon } from "../icons";
import { useApi } from "../hooks";
import { CrumbLeaf } from "../components/Crumbs";
import { api, errorText } from "../lib/api";
import { dateShort, dateTime, fmt, plural } from "../lib/format";
import { batchChip } from "../lib/status";
import { useApp } from "../state";

const PAGE_SIZE = 10;
const REASONS = [["defective", "Defective"], ["damaged", "Damaged"], ["wrong_spec", "Wrong spec"],
                 ["process_loss", "Process loss"], ["other", "Other"]];
const REASON = Object.fromEntries(REASONS);

/** The parts of a batch that were wasted. Used when completing a batch, or after. */
function ScrapModal({ batch, completing, onClose }) {
  const { bump, toast } = useApp();
  const [rows, setRows] = useState(() => Object.fromEntries(batch.items.map((i) => [i.item.id, { qty: "", reason: "defective", note: "" }])));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (id, patch) => setRows({ ...rows, [id]: { ...rows[id], ...patch } });

  const submit = async () => {
    const entries = [];
    for (const i of batch.items) {
      const r = rows[i.item.id];
      if (!r.qty.trim()) continue;
      const n = Number(r.qty);
      if (!Number.isInteger(n) || n < 1) { setError(`Scrap for ${i.item.name} must be a whole number.`); return; }
      if (n + i.scrapped > i.qty) { setError(`${i.item.name}: scrap cannot be more than the ${fmt(i.qty)} the batch used.`); return; }
      entries.push({ item_id: i.item.id, qty: n, reason: r.reason, note: r.note.trim() || null });
    }
    if (!completing && entries.length === 0) { setError("Enter the scrap for at least one part."); return; }
    setBusy(true);
    try {
      if (entries.length) await api.post(`/api/batches/${batch.id}/scrap`, { entries });
      if (completing) await api.post(`/api/batches/${batch.id}/complete`);
      bump();
      toast(completing ? `${batch.batch_no} completed` : "Scrap recorded");
      onClose();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  return (
    <Modal title={completing ? `Complete ${batch.batch_no}` : `Scrap for ${batch.batch_no}`} onClose={onClose}
           onSubmit={submit} submitLabel={completing ? "Complete batch" : "Record scrap"} busy={busy} error={error}>
      <p className="mu">Parts that were wasted in this batch. Leave empty what was fine.</p>
      <div className="olines">
        {batch.items.map((i) => (
          <div key={i.item.id} className="oline scr">
            <span><b>{i.item.name}</b><small>{fmt(i.qty)} used{i.scrapped ? ` · ${fmt(i.scrapped)} scrapped` : ""}</small></span>
            <input type="text" inputMode="numeric" aria-label={`Scrap quantity for ${i.item.name}`} placeholder="Scrap qty"
                   value={rows[i.item.id].qty} onChange={(e) => set(i.item.id, { qty: e.target.value })} />
            <select aria-label={`Reason for ${i.item.name}`} value={rows[i.item.id].reason}
                    onChange={(e) => set(i.item.id, { reason: e.target.value })}>
              {REASONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </div>))}
      </div>
    </Modal>
  );
}

function useBatchStep() {
  const { bump, toast } = useApp();
  const navigate = useNavigate();
  return async (batch, action) => {
    try {
      await api.post(`/api/batches/${batch.id}/${action}`);
      bump();
      toast(action === "start" ? `${batch.batch_no} started` : `${batch.batch_no} completed`);
    } catch (e) {
      if (e.status === 409 && e.detail?.short_items) {
        toast(`${batch.batch_no} blocked · ${e.detail.short_items.length} short`);
        navigate(`/batches/${batch.id}`);
      } else {
        toast(errorText(e));
      }
    }
  };
}

function NewBatchModal({ onClose }) {
  const navigate = useNavigate();
  const { bump, toast } = useApp();
  const products = useApi("/api/products");
  const [productId, setProductId] = useState("");
  const [qty, setQty] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const chosen = productId || String(products.data?.[0]?.id || "");

  const submit = async () => {
    if (!/^\d+$/.test(qty.trim()) || Number(qty) < 1) { setError("Quantity must be a positive whole number."); return; }
    setBusy(true);
    try {
      const batch = await api.post("/api/batches", { product_id: Number(chosen), qty: Number(qty) });
      bump();
      toast(`${batch.batch_no} created`);
      onClose();
      navigate(`/batches/${batch.id}`);
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  return (
    <Modal title="New batch" onClose={onClose} onSubmit={submit} submitLabel="Create batch" busy={busy} error={error}>
      <Field label="Product">
        <select value={chosen} onChange={(e) => setProductId(e.target.value)}>
          {products.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
      <Field label="Quantity"><input type="text" inputMode="numeric" value={qty}
                                     onChange={(e) => setQty(e.target.value)} /></Field>
    </Modal>
  );
}

export function Batches() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const step = useBatchStep();
  const [creating, setCreating] = useState(false);
  const [params, setParams] = useSearchParams();
  const status = params.get("status") || "all";
  const page = Number(params.get("page") || 1);
  const list = useApi("/api/batches", { status: status === "all" ? "" : status, page, page_size: PAGE_SIZE });
  const counts = list.data?.counts;
  const change = (next) => {
    const merged = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) { if (v) merged.set(k, v); else merged.delete(k); }
    setParams(merged, { replace: true });
  };
  const allowed = can("manage_batches");

  return (
    <>
      <div className="toolbar">
        <Seg label="Status" value={status} onChange={(v) => change({ status: v === "all" ? "" : v, page: "" })}
             options={[["all", "All", counts?.all], ["planned", "Planned", counts?.planned],
                       ["in_production", "In production", counts?.in_production],
                       ["completed", "Completed", counts?.completed]]} />
        <Can action="manage_batches"><span className="sp">
          <button type="button" className="btn p" onClick={() => setCreating(true)}><Icon name="plus" /> New batch</button></span></Can>
      </div>
      <section className="panel flush">
        <Async state={list}>
          {(data) => (
            <>
              <table className="dense">
                <thead><tr><th>Batch</th><th>Product</th><th className="n c-un">Quantity</th><th>Status</th>
                  <th className="c-cr">Created</th><th className="act" /></tr></thead>
                <tbody>
                  {data.items.map((b) => (
                    <tr key={b.id} className="r" tabIndex={0} onClick={() => navigate(`/batches/${b.id}`)}
                        onKeyDown={(e) => { if (e.key === "Enter") navigate(`/batches/${b.id}`); }}>
                      <td className="code"><b>{b.batch_no}</b></td>
                      <td className="nm"><b>{b.product.name}</b>{b.order_number && <small className="plain">{b.order_number}</small>}</td>
                      <td className="n c-un">{fmt(b.qty)}</td>
                      <td><Chip {...batchChip(b.status)} /></td>
                      <td className="mu c-cr">{dateShort(b.created_at)}</td>
                      <td className="act">
                        {allowed && b.status === "planned" && <button type="button" className="btn s" onClick={(e) => { e.stopPropagation(); step(b, "start"); }}>Start</button>}
                        {allowed && b.status === "in_production" && <button type="button" className="btn s" onClick={(e) => { e.stopPropagation(); step(b, "complete"); }}>Complete</button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data.items.length === 0 && <Empty>No batches</Empty>}
              <Pager total={data.total} size={PAGE_SIZE} page={page} onPage={(p) => change({ page: p === 1 ? "" : p })} />
            </>
          )}
        </Async>
      </section>
      {creating && <NewBatchModal onClose={() => setCreating(false)} />}
    </>
  );
}

export function BatchDetail() {
  const { id } = useParams();
  const step = useBatchStep();
  const { can } = useAuth();
  const [scrapping, setScrapping] = useState(null);
  const state = useApi(`/api/batches/${id}`);
  if (state.error?.status === 404) {
    return (<><CrumbLeaf label="Not found" /><Empty>Batch not found</Empty></>);
  }
  return (
    <Async state={state}>
      {(b) => {
        const planned = b.status === "planned";
        return (
          <>
            <CrumbLeaf label={b.batch_no} />
            <header className="dh3">
              <div><small className="code">Created by {b.created_by.name} · {dateTime(b.created_at)}</small>
                <h2>{b.batch_no}</h2>
                <div className="dsub"><Chip {...batchChip(b.status)} />
                  <span className="mu">{b.product.name} · {fmt(b.qty)} units
                    {b.order && <> · <Link className="code" to={`/orders/${b.order.id}`}>{b.order.number}</Link></>}</span></div>
                {(b.started_at || b.completed_at) && (
                  <p className="mu" style={{ marginTop: 8 }}>
                    {b.started_at && `Started ${dateTime(b.started_at)}`}
                    {b.completed_at && ` · Completed ${dateTime(b.completed_at)}`}</p>)}
              </div>
              <div className="da">
                {b.allowed_actions.includes("start") && <button type="button" className="btn p" onClick={() => step(b, "start")}>Start batch</button>}
                {b.allowed_actions.includes("complete") && <button type="button" className="btn p" onClick={() => setScrapping("complete")}>Complete batch</button>}
                {can("manage_batches") && !planned && <button type="button" className="btn" onClick={() => setScrapping("scrap")}>Record scrap</button>}
              </div>
            </header>
            {b.blocked.length > 0 && (
              <div className="blocked" role="alert">
                <b>Cannot start: {plural(b.blocked.length, "item")} {b.blocked.length === 1 ? "is" : "are"} short</b>
                <ul>{b.blocked.map((s) => (
                  <li key={s.item_id}><span>{s.name}</span>
                    <span className="num">needs {fmt(s.needed)}, has {fmt(s.on_hand)}</span></li>))}</ul>
              </div>
            )}
            <section className="panel"><div className="ph"><h2>{planned ? "Items required" : "Items consumed"}</h2></div>
              <table>
                <thead><tr><th>Item</th><th className="n c-min">Per unit</th><th className="n">{planned ? "Required" : "Consumed"}</th>
                  {!planned && <th className="n">Scrapped</th>}
                  {planned && <><th className="n">On hand</th><th>Status</th></>}</tr></thead>
                <tbody>
                  {b.items.map((row) => (
                    <tr key={row.item.id}>
                      <td className="nm"><b><Link className="et" to={`/stock/${row.item.id}`}>{row.item.name}</Link></b><small>{row.item.code}</small></td>
                      <td className="n mu c-min">{row.per_unit}</td>
                      <td className="n"><b>{fmt(row.qty)}</b></td>
                      {!planned && <td className={`n ${row.scrapped ? "due over" : "mu"}`}>{row.scrapped ? fmt(row.scrapped) : "–"}</td>}
                      {planned && <><td className="n">{fmt(row.on_hand)}</td>
                        <td>{row.short_by > 0 ? <span className="chip out">Short {fmt(row.short_by)}</span> : <span className="chip ok">Enough</span>}</td></>}
                    </tr>
                  ))}
                </tbody>
              </table></section>
            {b.scrap.length > 0 && (
              <section className="panel" style={{ marginTop: 20 }}><div className="ph"><h2>Scrap</h2></div>
                <table>
                  <thead><tr><th>Item</th><th className="n">Quantity</th><th>Reason</th><th className="c-min">Recorded by</th></tr></thead>
                  <tbody>
                    {b.scrap.map((s, i) => (
                      <tr key={i}>
                        <td className="nm"><b><Link className="et" to={`/stock/${s.item.id}`}>{s.item.name}</Link></b>
                          <small>{s.note || s.item.code}</small></td>
                        <td className="n"><b>{fmt(s.qty)}</b></td>
                        <td>{REASON[s.reason]}</td>
                        <td className="mu c-min">{s.user} · {dateTime(s.created_at)}</td>
                      </tr>))}
                  </tbody>
                </table></section>)}
            {scrapping && <ScrapModal batch={b} completing={scrapping === "complete"} onClose={() => setScrapping(null)} />}
          </>
        );
      }}
    </Async>
  );
}
