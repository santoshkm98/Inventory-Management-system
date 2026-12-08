import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth";
import { Async, Chip, Empty, Field, Modal } from "../components/ui";
import { Icon } from "../icons";
import { useApi, useDebounced } from "../hooks";
import { api, errorText } from "../lib/api";
import { dateTime, fmt } from "../lib/format";
import { kindLabel, stockChip } from "../lib/status";
import { useApp } from "../state";

const ACTION = { add: "Added", change: "Changed", remove: "Removed" };

/** Finds a part by name or code and picks it. */
function PartPicker({ chosen, onPick }) {
  const [text, setText] = useState("");
  const q = useDebounced(text.trim(), 250);
  const found = useApi("/api/stock", { q, page_size: 6 }, q.length > 0);
  return (
    <div className="picker">
      {chosen ? (
        <div className="picked"><b>{chosen.name}</b><small>{chosen.code}</small>
          <button type="button" className="btn s" onClick={() => onPick(null)}>Change</button></div>
      ) : (
        <>
          <input type="text" value={text} placeholder="Search part or code" autoComplete="off"
                 onChange={(e) => setText(e.target.value)} />
          {q && found.data && (
            <ul className="pick-list">
              {found.data.items.length === 0 && <li className="mu">No parts match</li>}
              {found.data.items.map((i) => (
                <li key={i.id}><button type="button" onClick={() => onPick(i)}>
                  <b>{i.name}</b><small>{i.code} · {kindLabel(i.kind)}</small></button></li>))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

function useSave(onDone, message) {
  const { bump, toast } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (call) => {
    setBusy(true);
    setError("");
    try {
      await call();
      bump();
      toast(message);
      onDone();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };
  return { busy, error, run, fail: setError };
}

/** Adds a part to a product (assemblyId empty) or to a sub-assembly. */
function AddPartModal({ base, title, onClose }) {
  const [part, setPart] = useState(null);
  const [qty, setQty] = useState("1");
  const [reason, setReason] = useState("");
  const { busy, error, run, fail } = useSave(onClose, "Part added");
  const submit = () => {
    if (!part) return fail("Choose a part.");
    if (!/^\d+$/.test(qty.trim()) || Number(qty) < 1) return fail("Quantity per unit is a whole number from 1.");
    return run(() => api.post(`${base}/parts`, { item_id: part.id, qty: Number(qty), reason: reason.trim() || null }));
  };
  return (
    <Modal title={title} onClose={onClose} onSubmit={submit} submitLabel="Add part" busy={busy} error={error}>
      <Field label="Part"><PartPicker chosen={part} onPick={setPart} /></Field>
      <Field label="Quantity per unit"><input type="text" inputMode="numeric" value={qty}
                                              onChange={(e) => setQty(e.target.value)} /></Field>
      <Field label="Reason"><input type="text" value={reason} maxLength={300} placeholder="Optional"
                                   onChange={(e) => setReason(e.target.value)} /></Field>
    </Modal>
  );
}

function ChangeModal({ base, node, onClose }) {
  const [qty, setQty] = useState(String(node.qty_per_unit));
  const [reason, setReason] = useState("");
  const { busy, error, run, fail } = useSave(onClose, "Quantity updated");
  const submit = () => {
    if (!/^\d+$/.test(qty.trim()) || Number(qty) < 1) return fail("Quantity per unit is a whole number from 1.");
    return run(() => api.patch(`${base}/parts/${node.item.id}`, { qty: Number(qty), reason: reason.trim() || null }));
  };
  return (
    <Modal title={`Quantity of ${node.item.name}`} onClose={onClose} onSubmit={submit}
           submitLabel="Save" busy={busy} error={error}>
      <Field label="Quantity per unit"><input type="text" inputMode="numeric" value={qty}
                                              onChange={(e) => setQty(e.target.value)} /></Field>
      <Field label="Reason"><input type="text" value={reason} maxLength={300} placeholder="Optional"
                                   onChange={(e) => setReason(e.target.value)} /></Field>
    </Modal>
  );
}

function RemoveModal({ base, node, onClose }) {
  const [reason, setReason] = useState("");
  const { busy, error, run } = useSave(onClose, "Part removed");
  return (
    <Modal title={`Remove ${node.item.name}`} onClose={onClose} submitLabel="Remove part" busy={busy} error={error}
           onSubmit={() => run(() => api.post(`${base}/parts/${node.item.id}/remove`, { reason: reason.trim() || null }))}>
      <Field label="Reason"><input type="text" value={reason} maxLength={300} placeholder="Optional"
                                   onChange={(e) => setReason(e.target.value)} /></Field>
    </Modal>
  );
}

function Row({ node, depth, base, canEdit, ask }) {
  const [open, setOpen] = useState(true);
  const chip = stockChip(node.status);
  const parts = node.children.length > 0;
  return (
    <>
      <tr>
        <td className="nm" style={{ paddingLeft: 12 + depth * 22 }}>
          <div className="bn">
            {parts
              ? <button type="button" className="tg" aria-label={open ? "Hide parts" : "Show parts"}
                        onClick={() => setOpen(!open)}><Icon name={open ? "down" : "chevR"} size={14} /></button>
              : <span className="tg" />}
            <div><b><Link to={`/stock/${node.item.id}`}>{node.item.name}</Link></b>
              <small>{node.item.code} · {kindLabel(node.item.kind)}</small></div>
          </div>
        </td>
        <td className="n">{fmt(node.qty_per_unit)}</td>
        <td className="n">{fmt(node.on_hand)}</td>
        <td><Chip {...chip} /></td>
        {canEdit && (
          <td className="n bact">
            {node.item.kind === "sub_assembly" && (
              <button type="button" className="btn s" onClick={() => ask({ type: "add", base: `/api/bom/assembly/${node.item.id}`, title: `Add a part to ${node.item.name}` })}>
                <Icon name="plus" size={14} /></button>)}
            <button type="button" className="btn s" onClick={() => ask({ type: "change", base, node })}>Edit</button>
            <button type="button" className="btn s" onClick={() => ask({ type: "remove", base, node })}>Remove</button>
          </td>)}
      </tr>
      {open && node.children.map((child) => (
        <Row key={child.item.id} node={child} depth={depth + 1} canEdit={canEdit} ask={ask}
             base={`/api/bom/assembly/${node.item.id}`} />))}
    </>
  );
}

function Build({ productId }) {
  const [text, setText] = useState("100");
  const qty = useDebounced(text.trim(), 300);
  const valid = /^\d+$/.test(qty) && Number(qty) >= 1 && Number(qty) <= 1000000;
  const state = useApi(`/api/bom/${productId}/build`, { qty }, valid);
  return (
    <section className="panel mb">
      <div className="ph"><h2>Build</h2>
        <label className="sr" htmlFor="bq">Units to build</label>
        <input id="bq" type="text" inputMode="numeric" className="bq" value={text}
               onChange={(e) => setText(e.target.value)} /></div>
      {!valid ? <Empty>Enter a quantity from 1 to 1,000,000</Empty> : (
        <Async state={state}>
          {(d) => {
            const short = d.raw.filter((r) => r.short_by > 0);
            const make = d.lines.filter((l) => l.is_assembly && l.to_make > 0);
            return (
              <>
                <div className="mv-sum">
                  <div><b className="num">{fmt(d.raw.length)}</b><span>Parts needed</span></div>
                  <div><b className={`num ${short.length ? "neg" : ""}`}>{fmt(short.length)}</b><span>Parts short</span></div>
                  <div><b className="num">{fmt(make.length)}</b><span>Sub-assemblies to make</span></div>
                </div>
                <table className="dense">
                  <thead><tr><th>Part</th><th className="n">Needed</th><th className="n">On hand</th><th className="n">Short</th></tr></thead>
                  <tbody>
                    {d.raw.map((r) => (
                      <tr key={r.item.id}>
                        <td className="nm"><b><Link to={`/stock/${r.item.id}`}>{r.item.name}</Link></b>
                          <small>{r.item.code}{r.via.length ? ` · for ${r.via.join(", ")}` : ""}</small></td>
                        <td className="n">{fmt(r.needed)}</td><td className="n">{fmt(r.on_hand)}</td>
                        <td className={`n ${r.short_by ? "due over" : "mu"}`}>{r.short_by ? fmt(r.short_by) : "–"}</td>
                      </tr>))}
                  </tbody>
                </table>
              </>
            );
          }}
        </Async>)}
    </section>
  );
}

export default function Bom() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const products = useApi("/api/bom");
  const [division, setDivision] = useState("");
  const [dialog, setDialog] = useState(null);
  const canEdit = can("edit_bom");
  const rows = products.data || [];
  const productId = Number(params.get("product")) || rows[0]?.id;
  const divisions = [...new Set(rows.map((p) => p.division))];
  const shown = rows.filter((p) => !division || p.division === division);

  useEffect(() => {
    if (!params.get("product") && rows[0]) setParams({ product: rows[0].id }, { replace: true });
  }, [rows.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const detail = useApi(productId ? `/api/bom/${productId}` : "", {}, Boolean(productId));
  const close = () => setDialog(null);
  const base = `/api/bom/${productId}`;

  return (
    <>
      <div className="toolbar">
        <label className="sr" htmlFor="bdiv">Division</label>
        <select id="bdiv" value={division} onChange={(e) => setDivision(e.target.value)}>
          <option value="">All divisions</option>
          {divisions.map((d) => <option key={d} value={d}>{d}</option>)}
        </select>
        <label className="sr" htmlFor="bprod">Product</label>
        <select id="bprod" value={productId || ""} onChange={(e) => setParams({ product: e.target.value })}>
          {shown.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.parts})</option>)}
        </select>
        {canEdit && productId && (
          <button type="button" className="btn p" onClick={() => setDialog({ type: "add", base, title: "Add a part" })}>
            <Icon name="plus" /> Add part</button>)}
      </div>
      {!productId ? <section className="panel"><Empty>No products yet</Empty></section> : (
        <Async state={detail}>
          {(d) => (
            <>
              <section className="panel flush mb">
                <div className="ph pad"><h2>{d.product.name}</h2><small className="plain">{d.product.code} · {d.product.division}</small></div>
                {d.parts.length === 0 ? <Empty>No parts on this product</Empty> : (
                  <table className="dense">
                    <thead><tr><th>Part</th><th className="n">Per unit</th><th className="n">On hand</th><th>Status</th>{canEdit && <th />}</tr></thead>
                    <tbody>
                      {d.parts.map((node) => (
                        <Row key={node.item.id} node={node} depth={0} base={base} canEdit={canEdit} ask={setDialog} />))}
                    </tbody>
                  </table>)}
              </section>
              <Build productId={productId} />
              <section className="panel">
                <div className="ph"><h2>Changes</h2></div>
                {d.history.length === 0 ? <Empty>No changes recorded</Empty> : (
                  <ul className="feed">
                    {d.history.map((h, i) => (
                      <li key={i}>
                        <span className="ei"><Icon name="doc" size={16} /></span>
                        <span className="et">{ACTION[h.action]} {h.item.name}
                          {h.action === "change" ? `: ${h.old_qty} to ${h.new_qty}` : h.new_qty ? ` × ${h.new_qty}` : ""}
                          {h.reason ? ` · ${h.reason}` : ""} · {h.user}</span>
                        <time>{dateTime(h.created_at)}</time>
                      </li>))}
                  </ul>)}
              </section>
            </>
          )}
        </Async>)}
      {dialog?.type === "add" && <AddPartModal base={dialog.base} title={dialog.title} onClose={close} />}
      {dialog?.type === "change" && <ChangeModal base={dialog.base} node={dialog.node} onClose={close} />}
      {dialog?.type === "remove" && <RemoveModal base={dialog.base} node={dialog.node} onClose={close} />}
    </>
  );
}
