import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth";
import { Chip, Empty, Field, Loading, Seg } from "../components/ui";
import { Icon } from "../icons";
import { useApi, useDebounced } from "../hooks";
import { api, errorText } from "../lib/api";
import { fmt, plural } from "../lib/format";
import { stockChip } from "../lib/status";
import { useApp } from "../state";

const parseQty = (text) => (/^\d+$/.test(text.trim()) && Number(text) >= 1 && Number(text) <= 1000000
  ? Number(text) : null);
const QTY_ERROR = "Quantity must be a positive whole number.";

/** Every item, loaded page by page, for the item picker. */
function useAllItems() {
  const [items, setItems] = useState(null);
  const { version } = useApp();
  useEffect(() => {
    let live = true;
    (async () => {
      const all = [];
      for (let page = 1; ; page += 1) {
        const data = await api.get("/api/stock", { sort: "severity", page, page_size: 100 });
        all.push(...data.items);
        if (all.length >= data.total || data.items.length === 0) break;
      }
      if (live) setItems(all);
    })().catch(() => live && setItems([]));
    return () => { live = false; };
  }, [version]);
  return items;
}

function ProductForm({ onCreated }) {
  const products = useApi("/api/products");
  const [productId, setProductId] = useState("");
  const [qtyText, setQtyText] = useState("100");
  const [note, setNote] = useState("");
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const qty = parseQty(qtyText);
  const debounced = useDebounced(qty, 250);
  const chosen = productId || String(products.data?.[0]?.id || "");

  useEffect(() => {
    if (!chosen || debounced === null) { setPreview(null); return undefined; }
    let live = true;
    api.post("/api/requests/preview", { product_id: Number(chosen), qty: debounced })
      .then((data) => live && (setPreview(data), setError("")))
      .catch((e) => live && setError(errorText(e)));
    return () => { live = false; };
  }, [chosen, debounced]);

  const submit = async () => {
    setBusy(true);
    setError("");
    try {
      await onCreated(await api.post("/api/requests", {
        mode: "product", product_id: Number(chosen), qty, note: note.trim() || null }));
    } catch (e) {
      setError(errorText(e));
    }
    setBusy(false);
  };

  const short = preview?.rows.filter((r) => r.to_request > 0) || [];
  return (
    <>
      <section className="panel">
        <div className="form">
          <Field label="Product">
            <select value={chosen} onChange={(e) => setProductId(e.target.value)}>
              {products.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select></Field>
          <Field label="Quantity">
            <input type="text" inputMode="numeric" value={qtyText} onChange={(e) => setQtyText(e.target.value)} /></Field>
          {qty === null && <div className="lerr" role="alert">{QTY_ERROR}</div>}
          <Field label="Reason"><input type="text" placeholder="Why this is needed" maxLength={300} value={note}
                                      onChange={(e) => setNote(e.target.value)} /></Field>
          <button type="button" className="btn p" disabled={busy || qty === null || !preview || preview.nothing_needed}
                  onClick={submit}>
            {preview?.nothing_needed ? "Nothing to request"
              : <><Icon name="plus" /> Create request{preview ? ` · ${plural(preview.lines_to_create, "line")}` : ""}</>}
          </button>
          {error && <div className="lerr" role="alert">{error}</div>}
        </div>
      </section>
      <section className="panel">
        {!preview ? <Loading /> : (
          <>
            <div className="pv-h">
              <div><b className="pv-n num">{short.length}</b>of {preview.rows.length} items short
                <small style={{ display: "block" }}>Components for {fmt(preview.qty)} × {preview.product.name}</small></div>
              <div className="pv-t"><b className="num">{fmt(preview.units_to_request)}</b> units to request</div>
            </div>
            <table className="pvt">
              <thead><tr><th>Item</th><th className="n">Needed</th><th className="c-cv">Covered</th><th className="n">On hand</th>
                <th className="n c-un">Incoming</th><th className="n c-un">Open orders need</th><th className="n">To request</th></tr></thead>
              <tbody>
                {preview.rows.map((r) => (
                  <tr key={r.item_id} className={r.to_request ? "" : "cov"}>
                    <td className="nm"><b>{r.name}</b><small>{r.code} · {r.qty_per_unit} per unit</small></td>
                    <td className="n">{fmt(r.needed)}</td>
                    <td className="c-cv"><span className="cb" role="img" aria-label={`${r.covered_pct}% covered`}><i style={{ width: `${r.covered_pct}%` }} /></span>
                      <span className="cp num">{r.covered_pct}%</span></td>
                    <td className="n">{fmt(r.on_hand)}</td>
                    <td className="n c-un">{r.on_order ? fmt(r.on_order) : "–"}</td>
                    <td className="n c-un">{r.reserved ? fmt(r.reserved) : "–"}</td>
                    <td className="n">{r.to_request ? <b>{fmt(r.to_request)}</b> : <span className="chip ok">Covered</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>
    </>
  );
}

function ItemForm({ onCreated, initial }) {
  const items = useAllItems();
  const [itemId, setItemId] = useState(initial.item || "");
  const [qtyText, setQtyText] = useState(initial.qty || "");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const chosen = useMemo(() => items?.find((i) => String(i.id) === String(itemId)) || items?.[0],
    [items, itemId]);
  const qty = parseQty(qtyText);

  const submit = async () => {
    setBusy(true);
    setError("");
    try {
      await onCreated(await api.post("/api/requests", {
        mode: "item", item_id: chosen.id, qty, note: note.trim() || null }));
    } catch (e) {
      setError(errorText(e));
    }
    setBusy(false);
  };

  if (!items) return <section className="panel"><Loading /></section>;
  if (!chosen) return <section className="panel"><Empty>No items</Empty></section>;
  return (
    <>
      <section className="panel">
        <div className="form">
          <Field label="Item">
            <select value={chosen.id} onChange={(e) => setItemId(e.target.value)}>
              {items.map((i) => <option key={i.id} value={i.id}>{i.name} · {stockChip(i.status).label}</option>)}
            </select></Field>
          <Field label="Quantity">
            <input type="text" inputMode="numeric" value={qtyText} onChange={(e) => setQtyText(e.target.value)} /></Field>
          {qtyText !== "" && qty === null && <div className="lerr" role="alert">{QTY_ERROR}</div>}
          <Field label="Supplier"><input type="text" value={chosen.supplier.name} readOnly /></Field>
          <Field label="Reason"><input type="text" placeholder="Why this is needed" maxLength={300} value={note}
                                      onChange={(e) => setNote(e.target.value)} /></Field>
          <button type="button" className="btn p" disabled={busy || qty === null || !note.trim()} onClick={submit}>
            <Icon name="plus" /> Create request</button>
          {error && <div className="lerr" role="alert">{error}</div>}
        </div>
      </section>
      <section className="panel">
        <div className="pv-h"><div><b>{chosen.name}</b> <span className="code">{chosen.code}</span></div>
          <Chip {...stockChip(chosen.status)} /></div>
        <dl className="figs">
          <div><dd className="num">{fmt(chosen.on_hand)}</dd><dt>On hand</dt></div>
          <div><dd className="num">{fmt(chosen.min_level)}</dd><dt>Min</dt></div>
          <div><dd className="num">{fmt(chosen.needed)}</dd><dt>Needed</dt></div>
          <div><dd className="num">{qty === null ? "–" : fmt(qty)}</dd><dt>Requesting</dt></div>
        </dl>
      </section>
    </>
  );
}

export default function NewRequest() {
  const { can } = useAuth();
  const navigate = useNavigate();
  const { bump, toast } = useApp();
  const [params] = useSearchParams();
  const fromItem = params.get("item");
  const [mode, setMode] = useState(fromItem ? "item" : "product");

  if (!can("raise_request")) return <Empty>Your role cannot raise requests</Empty>;

  const created = async (result) => {
    bump();
    toast(result.message);
    if (result.created) navigate(`/purchasing/${result.request.id}`);
  };

  return (
    <>
      <div className="toolbar">
        <Seg label="Mode" value={mode} onChange={setMode} options={[["product", "Product"], ["item", "Item"]]} />
      </div>
      <div className="nr">
        {mode === "product"
          ? <ProductForm onCreated={created} />
          : <ItemForm onCreated={created} initial={{ item: fromItem, qty: params.get("qty") }} />}
      </div>
    </>
  );
}
