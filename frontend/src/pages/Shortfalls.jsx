import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth";
import { Async, Chip, Empty, Pager, Seg } from "../components/ui";
import Breakdown from "../components/Breakdown";
import { Icon } from "../icons";
import { useApi } from "../hooks";
import { api, errorText } from "../lib/api";
import { dateShort, fmt, plural } from "../lib/format";
import { urgencyChip } from "../lib/status";
import { useApp } from "../state";

const PAGE_SIZE = 12;
const WINDOWS = [["1", "This month"], ["2", "2 months"], ["3", "3 months"]];
const SHOW = {
  all: () => true,
  orders: (r) => !r.make_in_house && r.short_for_orders > 0,
  minimum: (r) => !r.make_in_house && r.short_for_orders === 0,
  make: (r) => r.make_in_house,
};

/** Each order or batch that draws on a part, and what covers it. */
export function NeedTable({ orders }) {
  if (!orders.length) return <p className="mu">No order needs it. This tops the stock up to its minimum.</p>;
  return (
    <table className="dense">
      <thead><tr><th>Order</th><th>Customer</th><th className="c-cr">Due</th><th className="n">Needs</th>
        <th className="n c-min">From stock</th><th className="n c-min">From incoming</th><th className="n">Short</th></tr></thead>
      <tbody>
        {orders.map((o) => (
          <tr key={`${o.kind}-${o.ref}`}>
            <td className="code"><b>{o.ref}</b></td>
            <td className="nm"><b>{o.customer}</b><small className="plain">{o.product}</small></td>
            <td className="mu c-cr">{o.due_date ? dateShort(o.due_date) : "No date"}</td>
            <td className="n">{fmt(o.needed)}</td>
            <td className="n mu c-min">{fmt(o.from_stock)}</td>
            <td className="n mu c-min">{o.from_on_order ? fmt(o.from_on_order) : "–"}</td>
            <td className={`n ${o.short ? "due over" : "mu"}`}>{o.short ? fmt(o.short) : "–"}</td>
          </tr>))}
      </tbody>
    </table>
  );
}

/** The orders that go short of a part, soonest first. */
function affected(orders) {
  const short = orders.filter((o) => o.short > 0);
  if (!short.length) return <span className="mu">Minimum stock only</span>;
  return (
    <span><b>{short.slice(0, 2).map((o, i) => (<span key={o.ref}>{i > 0 && ", "}<Link className="et" to={`/${o.kind === "order" ? "orders" : "batches"}/${o.ref_id}`}>{o.ref}</Link></span>))}</b>
      {short.length > 2 && <span className="mu"> and {short.length - 2} more</span>}</span>
  );
}

/** What the plant is short of and why: orders first, then the minimum stock level. */
export default function Shortfalls() {
  const { can } = useAuth();
  const { bump, toast } = useApp();
  const navigate = useNavigate();
  const [months, setMonths] = useState("3");
  const [show, setShow] = useState("orders");
  const [page, setPage] = useState(1);
  const [openId, setOpenId] = useState(null);
  const [picked, setPicked] = useState({});
  const [busy, setBusy] = useState(false);
  const state = useApi("/api/purchasing/shortfalls", { months });
  const canRaise = can("raise_request");
  const count = Object.keys(picked).length;
  // coming from a Low or Out part: show it, already ticked
  const [params, setParams] = useSearchParams();
  const wanted = Number(params.get("pick")) || null;
  useEffect(() => {
    const rows = state.data?.rows;
    if (!wanted || !rows) return;
    const at = rows.findIndex((r) => r.item_id === wanted);
    if (at >= 0 && !rows[at].make_in_house) {
      setShow("all");
      setPage(Math.floor(at / PAGE_SIZE) + 1);
      setPicked({ [wanted]: String(rows[at].suggested_qty) });
      setOpenId(wanted);
    }
    setParams({}, { replace: true });
  }, [wanted, state.data, setParams]);

  const toggle = (row) => {
    const next = { ...picked };
    if (next[row.item_id] === undefined) next[row.item_id] = String(row.suggested_qty);
    else delete next[row.item_id];
    setPicked(next);
  };

  const raise = async () => {
    const quantities = {};
    for (const [id, text] of Object.entries(picked)) {
      const n = Number(text);
      if (!Number.isInteger(n) || n < 1) { toast("Quantities are whole numbers from 1"); return; }
      quantities[id] = n;
    }
    setBusy(true);
    try {
      const made = await api.post("/api/purchasing/shortfalls/raise", { quantities, months: Number(months) });
      bump();
      setPicked({});
      toast(`${made.number} raised`);
      navigate(`/purchasing/${made.id}`);
    } catch (e) {
      toast(errorText(e));
      bump();
    } finally {
      setBusy(false);
    }
  };

  const counts = state.data?.counts;
  return (
    <>
      <div className="toolbar">
        <Seg label="Window" value={months} onChange={(v) => { setMonths(v); setPage(1); setPicked({}); }} options={WINDOWS} />
        <Seg label="Show" value={show} onChange={(v) => { setShow(v); setPage(1); }}
             options={[["orders", "Short for orders", counts?.for_orders], ["minimum", "Minimum stock only", counts?.minimum_only],
                       ["make", "Make in-house", counts?.make], ["all", "All", counts?.all]]} />
        {state.data && <span className="sp">Orders due by {dateShort(state.data.until)}</span>}
      </div>
      <section className="panel flush">
        <Async state={state}>
          {(data) => {
            const rows = data.rows.filter(SHOW[show]);
            const shown = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
            return rows.length === 0 ? <Empty>Nothing is short</Empty> : (
              <>
                <table className="dense">
                  <thead>
                    <tr>{canRaise && <th aria-label="Pick" />}<th>Part</th><th>Short from</th>
                      <th className="c-sup">Orders affected</th><th className="n">To buy</th><th className="act" /></tr>
                  </thead>
                  <tbody>
                    {shown.flatMap((r) => {
                      const on = picked[r.item_id] !== undefined;
                      const open = openId === r.item_id;
                      return [
                        <tr key={r.item_id} className={open ? "open" : ""}>
                          {canRaise && (
                            <td>{!r.make_in_house && (
                              <input type="checkbox" aria-label={`Pick ${r.name}`} checked={on} onChange={() => toggle(r)} />)}</td>)}
                          <td className="nm"><b><Link className="et" to={`/stock/${r.item_id}`}>{r.name}</Link></b>
                            <small className="plain">{r.make_in_house ? "Made in-house" : r.vendor}</small></td>
                          <td className="nm">{r.short_date ? <><b>{dateShort(r.short_date)}</b>{r.urgency !== "normal" && <small className="plain"><Chip {...urgencyChip(r.urgency)} /></small>}</> : <span className="mu">No order waiting</span>}</td>
                          <td className="c-sup">{affected(r.orders)}</td>
                          <td className="n">{on
                            ? <input type="number" min="1" step="1" className="pq" aria-label={`Quantity for ${r.name}`}
                                     value={picked[r.item_id]} onChange={(e) => setPicked({ ...picked, [r.item_id]: e.target.value })} />
                            : <><b>{fmt(r.suggested_qty)}</b>{r.suggested_qty > r.to_buy && <small className="plain">vendor minimum</small>}</>}</td>
                          <td className="act">
                            <button type="button" className={`btn s vd ${open ? "on" : ""}`} aria-expanded={open}
                                    onClick={() => setOpenId(open ? null : r.item_id)}>
                              {open ? "Hide" : "Why"}<Icon name="chevR" size={14} /></button></td>
                        </tr>,
                        open && (
                          <tr key={`${r.item_id}-why`} className="fcd">
                            <td colSpan={canRaise ? 6 : 5}><div className="why-box">
                              <Breakdown buy={r.suggested_qty} make={r.make_in_house} p={{
                                until: data.until, needed: r.needed_by_orders, on_hand: r.on_hand,
                                requested: r.requested, ordered: r.ordered, short: r.short_for_orders,
                                spare: Math.max(0, r.on_hand + r.on_order - r.needed_by_orders),
                                top_up: r.min_top_up, buy: r.to_buy, min_level: r.min_level, needed_later: 0 }} />
                              {r.order_by && <p className="mu">Order by {dateShort(r.order_by)} (lead time {r.lead_time_days} days)</p>}
                              <NeedTable orders={r.orders} /></div></td>
                          </tr>),
                      ];
                    })}
                  </tbody>
                </table>
                <Pager total={rows.length} size={PAGE_SIZE} page={page} onPage={setPage} />
              </>
            );
          }}
        </Async>
      </section>
      {canRaise && count > 0 && (
        <div className="raisebar">
          <span>{plural(count, "part")} picked</span>
          <button type="button" className="btn" onClick={() => setPicked({})}>Clear</button>
          <button type="button" className="btn p" disabled={busy} onClick={raise}>Raise requisition</button>
        </div>)}
    </>
  );
}
