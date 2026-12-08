import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import { Async, Chip, Empty, Modal, Pager, Seg } from "../components/ui";
import { Icon } from "../icons";
import { useApi } from "../hooks";
import { api, errorText } from "../lib/api";
import { fmt, monthLabel, plural } from "../lib/format";
import { useApp } from "../state";

const PAGE_SIZE = 12;
const CONFIDENCE = { good: ["ok", "Good"], fair: ["low", "Fair"], low: ["out", "Low"], unknown: ["r-cancelled", "Untested"] };
const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function Expected({ rows }) {
  const [page, setPage] = useState(1);
  if (!rows.length) return <Empty>No customer has a repeating month in this period</Empty>;
  return (
    <>
      <table className="dense">
        <thead><tr><th>Month</th><th>Customer</th><th>Product</th><th className="n">Usually</th>
          <th className="c-sup">Same month before</th><th>Order received</th></tr></thead>
        <tbody>
          {rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE).map((e) => (
            <tr key={`${e.month}-${e.customer}-${e.product_id}`}>
              <td className="nm"><b>{monthLabel(e.month)}</b></td>
              <td>{e.customer}</td>
              <td className="mu">{e.product}</td>
              <td className="n"><b>{fmt(e.typical_qty)}</b></td>
              <td className="c-sup mu">{e.past.map((p) => `${monthLabel(p.month)}: ${fmt(p.qty)}`).join(" · ")}</td>
              <td>{e.confirmed_qty ? <Chip cls="ok" label={`${fmt(e.confirmed_qty)} · ${e.confirmed_orders.join(", ")}`} />
                : <Chip cls="low" label="Not yet" />}</td>
            </tr>))}
        </tbody>
      </table>
      <Pager total={rows.length} size={PAGE_SIZE} page={page} onPage={setPage} />
    </>
  );
}

/** Past orders by month and year, with the busy months marked. */
function Years({ years }) {
  const all = years.flatMap((y) => y.months).filter((v) => v !== null);
  const average = all.reduce((n, v) => n + v, 0) / (all.length || 1);
  return (
    <table className="dense yg">
      <thead><tr><th>Year</th>{MONTH_NAMES.map((m) => <th key={m} className="n">{m}</th>)}</tr></thead>
      <tbody>
        {years.map((y) => (
          <tr key={y.year}><td><b>{y.year}</b></td>
            {y.months.map((v, i) => (
              <td key={MONTH_NAMES[i]} className={`n ${v !== null && v > average * 1.3 ? "peak" : v === null ? "mu" : ""}`}>
                {v === null ? "–" : fmt(v)}</td>))}</tr>))}
      </tbody>
    </table>
  );
}

function Products({ data }) {
  const [page, setPage] = useState(1);
  const [openId, setOpenId] = useState(null);
  if (!data.products.length) return <Empty>No past orders to learn from</Empty>;
  return (
    <>
      <table className="dense">
        <thead><tr><th>Product</th>{data.months.map((m) => <th key={m} className="n">{monthLabel(m)}</th>)}
          <th className="c-sup">How it is worked out</th><th>Reliability</th><th className="act" /></tr></thead>
        <tbody>
          {data.products.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE).flatMap((p) => {
            const open = openId === p.product_id;
            return [
              <tr key={p.product_id} className={open ? "open" : ""}>
                <td className="nm"><b>{p.name}</b></td>
                {p.forecast.map((f) => <td key={f.month} className="n"><b>{fmt(f.qty)}</b></td>)}
                <td className="c-sup mu">{p.label}</td>
                <td><Chip cls={CONFIDENCE[p.confidence][0]} label={CONFIDENCE[p.confidence][1]} />
                  {p.error_pct !== null && <small className="plain">off by {p.error_pct}% in testing</small>}</td>
                <td className="act">
                  <button type="button" className={`btn s vd ${open ? "on" : ""}`} aria-expanded={open}
                          onClick={() => setOpenId(open ? null : p.product_id)}>
                    {open ? "Hide" : "History"}<Icon name="chevR" size={14} /></button></td>
              </tr>,
              open && (
                <tr key={`${p.product_id}-h`} className="fcd">
                  <td colSpan={data.months.length + 4}><div className="why-box"><Years years={p.years} /></div></td></tr>),
            ];
          })}
        </tbody>
      </table>
      <Pager total={data.products.length} size={PAGE_SIZE} page={page} onPage={setPage} />
    </>
  );
}

function Parts({ data, months, picked, setPicked }) {
  const { can } = useAuth();
  const canRaise = can("raise_request");
  const [page, setPage] = useState(1);
  const rows = data.parts.filter((p) => p.extra_for_forecast > 0);
  if (!rows.length) return <Empty>Stock and open orders already cover the forecast</Empty>;
  const toggle = (row) => {
    const next = { ...picked };
    if (next[row.item_id] === undefined) next[row.item_id] = String(row.extra_for_forecast);
    else delete next[row.item_id];
    setPicked(next);
  };
  return (
    <>
      <table className="dense">
        <thead><tr>{canRaise && <th aria-label="Pick" />}<th>Part</th>
          {data.months.map((m) => <th key={m} className="n c-un">{monthLabel(m)}</th>)}
          <th className="n c-min">On hand</th><th className="n c-min">Incoming</th>
          <th className="n">Short for orders</th><th className="n">Extra for forecast</th></tr></thead>
        <tbody>
          {rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE).map((p) => (
            <tr key={`${months}-${p.item_id}`}>
              {canRaise && <td>{!p.make_in_house && (
                <input type="checkbox" aria-label={`Pick ${p.name}`} checked={picked[p.item_id] !== undefined} onChange={() => toggle(p)} />)}</td>}
              <td className="nm"><b><Link className="et" to={`/stock/${p.item_id}`}>{p.name}</Link></b>
                <small className="plain">{p.make_in_house ? "Made in-house" : p.short_month ? `Runs short in ${monthLabel(p.short_month)}` : p.code}</small></td>
              {p.months.map((m) => (
                <td key={m.month} className="n c-un">{fmt(m.expected)}
                  <small className="plain">{m.confirmed >= m.forecast && m.confirmed > 0 ? "ordered" : m.expected ? "forecast" : ""}</small></td>))}
              <td className="n mu c-min">{fmt(p.on_hand)}</td>
              <td className="n mu c-min">{p.on_order ? fmt(p.on_order) : "–"}</td>
              <td className={`n ${p.confirmed_gap ? "due over" : "mu"}`}>{p.confirmed_gap ? fmt(p.confirmed_gap) : "–"}</td>
              <td className="n">{picked[p.item_id] !== undefined
                ? <input type="number" min="1" step="1" className="pq" aria-label={`Quantity for ${p.name}`}
                         value={picked[p.item_id]} onChange={(e) => setPicked({ ...picked, [p.item_id]: e.target.value })} />
                : <b>{fmt(p.extra_for_forecast)}</b>}</td>
            </tr>))}
        </tbody>
      </table>
      <Pager total={rows.length} size={PAGE_SIZE} page={page} onPage={setPage} />
    </>
  );
}

const TEMPLATE = "month,customer,product,quantity\n2025-12,Customer name,Product name or code,100\n";

/** Loads earlier customer orders from a CSV file, so the forecast learns from them. */
function LoadModal({ onClose }) {
  const { bump, toast } = useApp();
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title="Load past orders" onClose={onClose} submitLabel="Load" busy={busy} error={error}
           onSubmit={async () => {
             if (!file) { setError("Choose a CSV file."); return; }
             setBusy(true);
             const form = new FormData();
             form.append("file", file);
             try {
               const r = await api.post("/api/demand-forecast/history", form);
               bump();
               toast(`${plural(r.rows, "order line")} loaded for ${plural(r.months, "month")}`);
               onClose();
             } catch (e) { setError(errorText(e)); setBusy(false); }
           }}>
      <p className="mu">Columns: month (YYYY-MM), customer, product, quantity. <a href={`data:text/csv;charset=utf-8,${encodeURIComponent(TEMPLATE)}`} download="past-orders.csv">Download a template</a></p>
      <label className="fld"><span>CSV file</span><input type="file" accept=".csv" onChange={(e) => setFile(e.target.files[0] || null)} /></label>
    </Modal>
  );
}

/** What customers are likely to order in the coming months, learned from three years of orders. */
export default function DemandForecast() {
  const { can } = useAuth();
  const { bump, toast } = useApp();
  const navigate = useNavigate();
  const [months, setMonths] = useState("3");
  const [view, setView] = useState("expected");
  const [picked, setPicked] = useState({});
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const state = useApi("/api/demand-forecast", { months });
  const count = Object.keys(picked).length;

  const raise = async () => {
    const quantities = {};
    for (const [id, text] of Object.entries(picked)) {
      const n = Number(text);
      if (!Number.isInteger(n) || n < 1) { toast("Quantities are whole numbers from 1"); return; }
      quantities[id] = n;
    }
    setBusy(true);
    try {
      const made = await api.post("/api/demand-forecast/raise", { quantities, months: Number(months) });
      bump();
      setPicked({});
      toast(`${made.number} raised from the forecast`);
      navigate(`/purchasing/${made.id}`);
    } catch (e) {
      toast(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const d = state.data;
  return (
    <>
      <div className="toolbar">
        <Seg label="Months ahead" value={months} onChange={(v) => { setMonths(v); setPicked({}); }}
             options={[["3", "Next 3 months"], ["6", "Next 6 months"]]} />
        <Seg label="View" value={view} onChange={setView}
             options={[["expected", "Expected orders", d?.expected_orders.length],
                       ["products", "Products", d?.products.length],
                       ["parts", "Parts to buy ahead", d?.parts.filter((p) => p.extra_for_forecast > 0).length]]} />
        {can("import_history") && <button type="button" className="btn" onClick={() => setLoading(true)}>Load past orders</button>}
        {d && <span className="sp">From {plural(d.history_months, "month")} of past orders</span>}
      </div>
      {d && !d.enough_for_seasons && d.history_months > 0 && (
        <section className="panel mb"><p className="mu">Two full years of history are needed before yearly patterns are shown.</p></section>)}
      <section className="panel flush">
        <Async state={state}>
          {(data) => (view === "expected" ? <Expected key={months} rows={data.expected_orders} />
            : view === "products" ? <Products key={months} data={data} />
              : <Parts key={months} data={data} months={months} picked={picked} setPicked={setPicked} />)}
        </Async>
      </section>
      {loading && <LoadModal onClose={() => setLoading(false)} />}
      {view === "parts" && can("raise_request") && count > 0 && (
        <div className="raisebar">
          <span>{plural(count, "part")} picked</span>
          <button type="button" className="btn" onClick={() => setPicked({})}>Clear</button>
          <button type="button" className="btn p" disabled={busy} onClick={raise}>Raise requisition from forecast</button>
        </div>)}
    </>
  );
}
