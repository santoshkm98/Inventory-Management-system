import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Async, Chip, Empty, Pager, Seg } from "../components/ui";
import { useApi, useDebounced, useWidth } from "../hooks";
import { dateShort, fmt, monthLabel } from "../lib/format";
import { divisionShort, outlookChip } from "../lib/status";

const PAGE_SIZE = 12;
const PERIODS = [["1", "This month"], ["3", "3 months"], ["6", "6 months"]];

const compact = (n) => (n >= 100000 ? `${(n / 100000).toFixed(1)}L` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n));

function Card({ tone, label, value, note }) {
  return (
    <div className={`kpi k-${tone}`}>
      <span className="kl"><i />{label}</span>
      <span className="kv">{fmt(value)}</span>
      <span className="kd">{note}</span>
    </div>
  );
}

/** Grouped bars, one group per month, with every number written on its bar. */
function MonthBars({ title, months, series }) {
  const [ref, measured] = useWidth();
  const width = Math.max(260, measured);
  const height = 210;
  const pad = { top: 22, bottom: 28 };
  const top = Math.max(1, ...series.flatMap((s) => s.values));
  const group = width / months.length;
  const bar = Math.max(8, Math.min(34, group / (series.length + 1.4)));
  const base = height - pad.bottom;
  const y = (v) => base - (v / top) * (base - pad.top);
  return (
    <section className="panel s6">
      <div className="ph"><h2>{title}</h2>
        <div className="lg">{series.map((s) => <span key={s.label}><i className={`cb-${s.cls}`} />{s.label}</span>)}</div></div>
      <div ref={ref}>
        <svg viewBox={`0 0 ${width} ${height}`} width="100%" role="img" aria-label={title}>
          <line className="gl" x1="0" x2={width} y1={base} y2={base} />
          {months.map((m, i) => {
            const left = group * i + group / 2 - (bar * series.length + 4 * (series.length - 1)) / 2;
            return (
              <g key={m}>
                {series.map((s, k) => {
                  const x = left + k * (bar + 4);
                  const v = s.values[i];
                  return (
                    <g key={s.label}>
                      <rect className={`cb-${s.cls}`} x={x} y={y(v)} width={bar} height={Math.max(v ? 2 : 0, base - y(v))} rx="2" />
                      <text className="cl" x={x + bar / 2} y={y(v) - 5} textAnchor="middle">{compact(v)}</text>
                    </g>
                  );
                })}
                <text className="ax" x={group * i + group / 2} y={height - 8} textAnchor="middle">{monthLabel(m)}</text>
              </g>
            );
          })}
        </svg>
      </div>
    </section>
  );
}

/** One part, month by month: what is in stock, what arrives, which orders take it, what is left. */
function Detail({ id, months, cols }) {
  const state = useApi(`/api/stock-forecast/${id}`, { months });
  return (
    <tr className="fcd">
      <td colSpan={cols}>
        <Async state={state}>
          {(d) => (
            <div className="fcd-g">
              {d.months.map((m) => (
                <div key={m.month} className="fcd-m">
                  <h4>{monthLabel(m.month)}</h4>
                  <div className="fcd-r"><span>Stock at start</span><b>{fmt(m.opening)}</b></div>
                  {m.requests.map((r) => (
                    <div key={`${r.number}-${r.qty}`} className="fcd-r in">
                      <span><Link to={`/purchasing/${r.id}`}>{r.number}</Link> · {r.status === "ordered" ? "ordered, expected" : "requested, earliest"} {dateShort(r.arrives)}</span>
                      <b>+{fmt(r.qty)}</b></div>))}
                  {m.orders.map((o) => (
                    <div key={`${o.kind}${o.ref_id}`} className="fcd-r out">
                      <span><Link to={o.kind === "order" ? `/orders/${o.ref_id}` : `/batches/${o.ref_id}`}>{o.ref}</Link>
                        {" · "}{o.customer}{o.due_date ? ` · due ${dateShort(o.due_date)}` : ""}</span>
                      <b>−{fmt(o.needed)}</b></div>))}
                  {m.orders.length === 0 && m.requests.length === 0 && <div className="fcd-r mu"><span>No orders or requests</span><b /></div>}
                  <div className={`fcd-r total ${m.unmet > 0 ? "bad" : m.closing < d.item.min_level ? "warn" : ""}`}>
                    <span>Left at month end</span><b>{fmt(m.closing)}</b></div>
                  {m.unmet > 0 && <div className="fcd-r bad"><span>Orders short by</span><b>{fmt(m.unmet)}</b></div>}
                </div>))}
              <Link className="fcd-open" to={`/stock/${d.item.id}`}>Open {d.item.code}</Link>
            </div>)}
        </Async>
      </td>
    </tr>
  );
}

export default function StockForecast() {
  const [openId, setOpenId] = useState(null);
  const [params, setParams] = useSearchParams();
  const months = params.get("months") || "3";
  const status = params.get("status") || "all";
  const division = params.get("division") || "";
  const supplier = params.get("supplier_id") || "";
  const page = Number(params.get("page") || 1);
  const [text, setText] = useState(params.get("q") || "");
  const q = useDebounced(text.trim(), 250);

  const change = (next) => {
    const merged = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      if (value === "" || value === null || value === undefined) merged.delete(key);
      else merged.set(key, value);
    }
    setParams(merged, { replace: true });
  };

  useEffect(() => {
    if ((params.get("q") || "") !== q) change({ q, page: "" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  const filters = useApi("/api/stock/filters");
  const list = useApi("/api/stock-forecast", {
    months, q: params.get("q") || "", division, supplier_id: supplier,
    status: status === "all" ? "" : status, page, page_size: PAGE_SIZE,
  });
  const counts = list.data?.counts;

  return (
    <>
      <Async state={list}>
        {(data) => (
          <>
            <div className="fcards">
              <Card tone="prod" label="Parts forecast" value={data.counts.all}
                    note={`next ${data.months.length === 1 ? "month" : `${data.months.length} months`}`} />
              <Card tone="out" label="Production shortage" value={data.counts.shortage}
                    note="demand more than stock" />
              <Card tone="low" label="Needs reorder" value={data.counts.reorder}
                    note="falls below minimum" />
              <Card tone="ok" label="Sufficient" value={data.counts.ok}
                    note="stock covers demand" />
            </div>
            <div className="grid mb">
              <MonthBars title="Demand and stock available" months={data.months} series={[
                { label: "Demand", cls: "info", values: data.chart.map((c) => c.demand) },
                { label: "Stock available", cls: "ok", values: data.chart.map((c) => c.available) }]} />
              <MonthBars title="Parts at risk" months={data.months} series={[
                { label: "Short of demand", cls: "out", values: data.chart.map((c) => c.short_items) },
                { label: "Below minimum", cls: "low", values: data.chart.map((c) => c.below_min_items) }]} />
            </div>
          </>
        )}
      </Async>
      <div className="toolbar one">
        <Seg label="Period" value={months} onChange={(v) => change({ months: v === "3" ? "" : v, page: "" })}
             options={PERIODS} />
        <label className="sr" htmlFor="fq">Search</label>
        <input id="fq" type="text" className="tsearch" placeholder="Search" value={text}
               onChange={(e) => setText(e.target.value)} />
        <label className="sr" htmlFor="fst">Outlook</label>
        <select id="fst" value={status} onChange={(e) => change({ status: e.target.value === "all" ? "" : e.target.value, page: "" })}>
          <option value="all">All outlooks</option>
          <option value="shortage">Shortage{counts ? ` (${counts.shortage})` : ""}</option>
          <option value="reorder">Reorder{counts ? ` (${counts.reorder})` : ""}</option>
          <option value="ok">OK{counts ? ` (${counts.ok})` : ""}</option>
        </select>
        <label className="sr" htmlFor="fdiv">Division</label>
        <select id="fdiv" value={division} onChange={(e) => change({ division: e.target.value, page: "" })}>
          <option value="">All divisions</option>
          {filters.data?.divisions.map((d) => <option key={d} value={d}>{d}</option>)}
        </select>
        <label className="sr" htmlFor="fsup">Vendor</label>
        <select id="fsup" value={supplier} onChange={(e) => change({ supplier_id: e.target.value, page: "" })}>
          <option value="">All vendors</option>
          {filters.data?.suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <span className="sp">{list.data ? `${list.data.total} parts` : ""}</span>
      </div>
      <section className="panel flush">
        <Async state={list}>
          {(data) => (
            <>
              <table className="dense fc">
                <thead>
                  <tr>
                    <th>Part</th>
                    <th className="n c-fx">On hand</th>
                    <th className="n c-fx" data-tip="Requested and ordered, counted in the month each is expected">Incoming</th>
                    {data.months.map((m, i) => (
                      <th key={m} className={`n ${i > 2 ? "c-mo" : "c-fm"}`}>{monthLabel(m)}</th>))}
                    <th className="n c-fx">Stockout</th>
                    <th>Outlook</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.flatMap((row) => [
                    <tr key={row.id} className={`r ${openId === row.id ? "open" : ""}`} tabIndex={0}
                        aria-expanded={openId === row.id}
                        onClick={() => setOpenId(openId === row.id ? null : row.id)}
                        onKeyDown={(e) => { if (e.key === "Enter") setOpenId(openId === row.id ? null : row.id); }}>
                      <td className="nm"><b>{row.name}</b><small>{row.code} · {divisionShort(row.division)}</small></td>
                      <td className="n c-fx"><b>{fmt(row.on_hand)}</b></td>
                      <td className={`n c-fx ${row.on_order ? "" : "mu"}`}>{row.on_order ? fmt(row.on_order) : "–"}</td>
                      {row.months.map((p, i) => (
                        <td key={p.month} className={`n fcm ${i > 2 ? "c-mo" : "c-fm"} ${
                          p.unmet > 0 ? "bad" : p.closing < row.min_level ? "warn" : ""}`}>
                          <b>{fmt(p.closing)}</b>
                          {p.demand > 0 && <small>−{fmt(p.demand)}</small>}
                          {p.receipts > 0 && <small className="in">+{fmt(p.receipts)}</small>}
                        </td>))}
                      <td className={`n c-fx ${row.stockout_date ? "due over" : "mu"}`}>
                        {row.stockout_date ? dateShort(row.stockout_date) : "–"}</td>
                      <td><Chip {...outlookChip(row.status)} /></td>
                    </tr>,
                    openId === row.id && <Detail key={`${row.id}-detail`} id={row.id} months={months} cols={5 + data.months.length} />,
                  ])}
                </tbody>
              </table>
              {data.items.length === 0 && <Empty>No parts match</Empty>}
              <Pager total={data.total} size={PAGE_SIZE} page={page} onPage={(p) => change({ page: p === 1 ? "" : p })} />
            </>
          )}
        </Async>
      </section>
    </>
  );
}
