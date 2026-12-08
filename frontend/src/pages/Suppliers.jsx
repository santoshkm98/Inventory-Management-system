import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Async, Chip, Empty, Seg } from "../components/ui";
import { Icon } from "../icons";
import { useApi } from "../hooks";
import { dateShort, fmt } from "../lib/format";

const PERIODS = [["30", "30 days"], ["90", "90 days"], ["all", "All time"]];
const FLAG = {
  late: { cls: "out", label: "Late often", tip: "On time less than 80% over 3 or more deliveries, and 2 or more days late on average" },
  quality: { cls: "out", label: "Quality", tip: "More than 2% of the parts batches used were scrapped" },
  price: { cls: "low", label: "Price rising", tip: "Parts cost on average more than 5% more than at first" },
};
const REASON = { defective: "Defective", damaged: "Damaged", wrong_spec: "Wrong spec", process_loss: "Process loss", other: "Other" };

const pct = (v) => (v === null || v === undefined ? "–" : `${v}%`);
const change = (v) => (v === null || v === undefined ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v)}%`);

/** One supplier: what is behind each number. */
function Detail({ id, period, cols }) {
  const state = useApi(`/api/suppliers/${id}`, { period });
  return (
    <tr className="fcd">
      <td colSpan={cols}>
        <Async state={state}>
          {(d) => (
            <div className="fcd-g sup-g">
              <div className="fcd-m">
                <h4>Late deliveries</h4>
                {d.overdue.map((o) => (
                  <div key={`o${o.request_id}`} className="fcd-r bad">
                    <span><Link to={`/purchasing/${o.request_id}`}>{o.number}</Link> · promised {dateShort(o.promised)}, not received</span>
                    <b>{o.days_late} d</b></div>))}
                {d.late_deliveries.map((l) => (
                  <div key={l.request_id} className="fcd-r">
                    <span><Link to={`/purchasing/${l.request_id}`}>{l.number}</Link> · promised {dateShort(l.promised)}, came {dateShort(l.received)}</span>
                    <b>{l.days_late} d</b></div>))}
                {d.overdue.length === 0 && d.late_deliveries.length === 0 && <div className="fcd-r mu"><span>None</span><b /></div>}
              </div>
              <div className="fcd-m">
                <h4>Scrap</h4>
                {d.scrap_by_reason.map((r) => (
                  <div key={r.reason} className="fcd-r"><span>{REASON[r.reason] || r.reason}</span><b>{fmt(r.qty)}</b></div>))}
                {d.worst_parts.map((p) => (
                  <div key={p.item_id} className="fcd-r">
                    <span><Link to={`/stock/${p.item_id}`}>{p.name}</Link> · {fmt(p.scrapped)} of {fmt(p.used)}</span>
                    <b>{pct(p.reject_pct)}</b></div>))}
                {d.scrap_by_reason.length === 0 && <div className="fcd-r mu"><span>None recorded</span><b /></div>}
              </div>
              <div className="fcd-m">
                <h4>Price changes</h4>
                {d.price_changes.map((c) => (
                  <div key={c.item_id} className="fcd-r">
                    <span><Link to={`/stock/${c.item_id}`}>{c.name}</Link> · {c.first_price} to {c.latest_price}</span>
                    <b className={c.change_pct > 0 ? "neg" : ""}>{change(c.change_pct)}</b></div>))}
                {d.price_changes.length === 0 && <div className="fcd-r mu"><span>No part ordered at two prices yet</span><b /></div>}
              </div>
            </div>)}
        </Async>
      </td>
    </tr>
  );
}

export default function Suppliers() {
  const [params, setParams] = useSearchParams();
  const period = params.get("period") || "all";
  const flag = params.get("flag") || "";
  const [openId, setOpenId] = useState(null);
  const state = useApi("/api/suppliers", { period, flag });

  const change_ = (next) => {
    const merged = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      if (value === "" || value === null || value === undefined) merged.delete(key);
      else merged.set(key, value);
    }
    setParams(merged, { replace: true });
  };

  return (
    <>
      <div className="toolbar one">
        <Seg label="Period" value={period} onChange={(v) => change_({ period: v === "all" ? "" : v })} options={PERIODS} />
        <label className="sr" htmlFor="sflag">Flag</label>
        <select id="sflag" value={flag} onChange={(e) => change_({ flag: e.target.value })}>
          <option value="">All suppliers</option>
          <option value="late">Late often</option>
          <option value="quality">Quality</option>
          <option value="price">Price rising</option>
        </select>
        <span className="sp">{state.data ? `${state.data.length} suppliers` : ""}</span>
      </div>
      <section className="panel flush">
        <Async state={state}>
          {(rows) => rows.length === 0 ? <Empty>No supplier data in this period</Empty> : (
            <table className="dense fc">
              <thead>
                <tr>
                  <th>Supplier</th>
                  <th className="n">Deliveries</th>
                  <th className="n">On time</th>
                  <th className="n c-fx">Avg delay</th>
                  <th className="n c-fx">Overdue now</th>
                  <th className="n">Scrap in use</th>
                  <th className="n c-fx">Rejected on receipt</th>
                  <th className="n c-fx">Price</th>
                  <th>Flags</th>
                  <th className="act" />
                </tr>
              </thead>
              <tbody>
                {rows.flatMap((r) => [
                  <tr key={r.id} className={`r ${openId === r.id ? "open" : ""}`} tabIndex={0}
                      aria-expanded={openId === r.id}
                      onClick={() => setOpenId(openId === r.id ? null : r.id)}
                      onKeyDown={(e) => { if (e.key === "Enter") setOpenId(openId === r.id ? null : r.id); }}>
                    <td className="nm"><b>{r.name}</b></td>
                    <td className="n">{fmt(r.deliveries)}</td>
                    <td className={`n ${r.on_time_pct !== null && r.on_time_pct < 80 ? "due over" : ""}`}>{pct(r.on_time_pct)}</td>
                    <td className="n c-fx">{r.avg_days_late ? `${r.avg_days_late} d` : "–"}</td>
                    <td className={`n c-fx ${r.overdue_now ? "due over" : "mu"}`}>{r.overdue_now || "–"}</td>
                    <td className={`n ${r.flags.includes("quality") ? "due over" : ""}`}>{pct(r.reject_pct)}</td>
                    <td className={`n c-fx ${r.units_refused ? "" : "mu"}`}>{pct(r.receipt_reject_pct)}</td>
                    <td className={`n c-fx ${r.flags.includes("price") ? "due over" : ""}`}>{change(r.avg_price_change_pct)}</td>
                    <td>{r.flags.length === 0 ? <span className="mu">–</span> : r.flags.map((f) => (
                      <span key={f} data-tip={FLAG[f].tip} className="flg"><Chip cls={FLAG[f].cls} label={FLAG[f].label} /></span>))}</td>
                    <td className="act">
                      <button type="button" className={`btn s vd ${openId === r.id ? "on" : ""}`} aria-expanded={openId === r.id}
                              onClick={(e) => { e.stopPropagation(); setOpenId(openId === r.id ? null : r.id); }}>
                        {openId === r.id ? "Hide details" : "View details"}<Icon name="chevR" size={14} /></button>
                    </td>
                  </tr>,
                  openId === r.id && <Detail key={`${r.id}-d`} id={r.id} period={period} cols={10} />,
                ])}
              </tbody>
            </table>)}
        </Async>
      </section>
    </>
  );
}
