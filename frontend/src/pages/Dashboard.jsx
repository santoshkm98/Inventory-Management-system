import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import { Async, Chip, Empty, Pager, Seg } from "../components/ui";
import { Icon } from "../icons";
import { useApi } from "../hooks";
import { dateShort, daysText, dueLabel, fmt, plural, runOutDate, timeAgo, urgency } from "../lib/format";
import { coverChip, orderChip, reasonParts, stockChip } from "../lib/status";
import SupplyAction from "../components/SupplyAction";
import { seesBuying, seesReceiving } from "../lib/access";
import { Gauge } from "../components/Visuals";

const SCALE_DAYS = 21;
// The dashboard looks ahead: what will be Out or Low, what is needed and what is due in this many days.
const PERIODS = [["7", "This week"], ["14", "14 days"], ["30", "30 days"], ["60", "60 days"]];
const AHEAD = { 7: "this week", 14: "next 14 days", 30: "next 30 days", 60: "next 60 days" };

function Kpi({ tone, label, value, note, to, delta }) {
  return (
    <Link className={`kpi k-${tone}`} to={to}>
      <span className="kl"><i />{label}</span>
      <span className="kv">{fmt(value)}</span>
      {delta ? <span className={`kd ${delta.tone}`}>{delta.text}</span> : <span className="kd">{note}</span>}
      {delta && note && <span className="kd">{note}</span>}
    </Link>
  );
}

function SeeReceiving() {
  const { user } = useAuth();
  return seesReceiving(user.role) ? <Link className="btn s" to="/receiving">Receiving</Link> : null;
}

function DaysBar({ item }) {
  if (!item.on_hand || item.days_left === null) return <span className="mu">–</span>;
  const days = item.days_left;
  const width = Math.max(2, (Math.min(days, SCALE_DAYS) / SCALE_DAYS) * 100);
  return (
    <>
      <span className="rtk" title={`${fmt(item.on_hand)} on hand · runs out about ${runOutDate(days)}`}>
        {[7, 14].map((d) => <i key={d} className="wk" style={{ left: `${(d / SCALE_DAYS) * 100}%` }} />)}
        <span className={`rf ${urgency(days)}`} style={{ width: `${width}%` }} />
      </span>
      <b className="num">{daysText(days)} d</b>
    </>
  );
}

function Why({ reason }) {
  const { lead, ref, rest } = reasonParts(reason);
  if (!ref) return <small className="why">{rest}</small>;
  return <small className="why">{lead} <b>{ref}</b> · {rest}</small>;
}

function Divisions({ rows, days, until }) {
  return (
    <section className="mb">
      <div className="sec-h"><h2>Divisions<span className="ahead">{AHEAD[days]}</span></h2>
        <div className="lg"><span><i className="sw-out" />Out</span><span><i className="sw-low" />Low</span>
          <span><i className="sw-ok" />OK</span></div></div>
      <div className="divs">
        {rows.map((d) => {
          const seg = (cls, n, name) => n > 0 && (
            <i className={`sg ${cls}`} style={{ flex: n }} title={`${d.division} · ${name}: ${n} of ${d.parts} parts`} />);
          return (
            <Link key={d.division} className="panel dv" to={`/stock?division=${encodeURIComponent(d.division)}`}>
              <div className="dv-h">
                <div><h3>{d.division}</h3><small>{d.parts ? `${fmt(d.needed_parts)} of ${plural(d.parts, "part")} needed` : "No parts yet"}</small></div>
              </div>
              <div className="dv-g"><Gauge pct={d.coverage_pct} /><small>{`Units covered by ${dateShort(until)}`}</small></div>
              <div className="dv-n">
                <div><b className="num">{fmt(d.needed_units)}</b><span>Needed</span></div>
                <div><b className={`num ${d.short_units ? "bad" : ""}`}>{fmt(d.short_units)}</b><span>Short</span></div>
              </div>
              <span className="bar" role="img"
                    aria-label={`${d.division}: ${d.out} out, ${d.low} low, ${d.ok} OK`}>
                {seg("out", d.out, "Out")}{seg("low", d.low, "Low")}{seg("ok", d.ok, "OK")}</span>
              <div className="dc"><i className="o">{d.out}</i><i className="l">{d.low}</i><i>{d.ok}</i></div>
              <div className="dv-s">
                <small className="lab">Biggest shortages</small>
                {d.top_shortages.length === 0
                  ? <span className="mu">{d.parts ? "None" : "–"}</span>
                  : d.top_shortages.map((s) => (
                    <div key={s.id} className="dv-row"><span>{s.name}</span><b className="num">−{fmt(s.shortfall)}</b></div>))}
              </div>
            </Link>
          );
        })}
      </div>
    </section>
  );
}

function NeedsAttention({ days }) {
  const navigate = useNavigate();
  const [status, setStatus] = useState("all");
  const [page, setPage] = useState(1);
  const state = useApi("/api/dashboard/attention", { status, period: days, page, page_size: 7 });
  const counts = state.data?.counts;
  const choose = (value) => { setStatus(value); setPage(1); };

  return (
    <section className="panel s8">
      <div className="ph"><h2>Needs attention<span className="ahead">{AHEAD[days]}</span></h2>
        {counts && <Seg label="Status" value={status} onChange={choose}
                        options={[["all", "All", counts.all], ["out", "Out", counts.out],
                                  ["low", "Low", counts.low]]} />}
      </div>
      <div className="arow h"><span>Item and why it is needed</span>
        <span className="am">Days of stock left</span><span className="as">Status</span><span /></div>
      <Async state={state}>
        {(data) => data.items.length === 0 ? <Empty>Nothing needs attention</Empty> : (
          <>
            {data.items.map((item) => {
              const chip = stockChip(item.status);
              return (
                <div key={item.id} className="arow" role="link" tabIndex={0}
                     onClick={() => navigate(`/stock/${item.id}?days=${days}`)}
                     onKeyDown={(e) => { if (e.key === "Enter") navigate(`/stock/${item.id}?days=${days}`); }}>
                  <span className="an"><b>{item.name}</b><Why reason={item.reason} /></span>
                  <span className="am"><DaysBar item={item} /></span>
                  <span className="as"><Chip {...chip} /></span>
                  <span className="aa"><SupplyAction itemId={item.id} name={item.name} supply={item.supply} /></span>
                </div>
              );
            })}
            <Pager total={data.total} size={7} page={page} onPage={setPage} />
          </>
        )}
      </Async>
    </section>
  );
}

function OrdersDue({ orders, summary, days }) {
  return (
    <section className="panel">
      <div className="ph"><h2>Orders due<span className="ahead">{AHEAD[days]}</span></h2><Link className="btn s" to="/orders">All orders</Link></div>
      <div className="dl-sum">
        <div><b className="num">{fmt(summary.due)}</b><span>Due</span></div>
        <div><b className={`num ${summary.overdue ? "bad" : ""}`}>{fmt(summary.overdue)}</b><span>Overdue</span></div>
        <div><b className={`num ${summary.short ? "bad" : ""}`}>{fmt(summary.short)}</b><span>Parts not in time</span></div>
      </div>
      {orders.length === 0 && <Empty>No open orders</Empty>}
      {orders.map((order) => {
        const chip = order.cover ? coverChip(order.cover) : orderChip(order.status);
        return (
          <Link key={order.id} className="orow" to={`/orders/${order.id}`}>
            <span className="an"><b>{order.customer}</b>
              <small className="plain">{order.number} · {order.product.name} × {fmt(order.qty)}</small></span>
            <span className="oc"><Chip {...chip} />
              <small>{order.overdue ? dueLabel(order.days_to_due, order.status)
                : order.days_to_due === 0 ? "Due today" : `Due ${dueLabel(order.days_to_due, order.status)}`}</small>
            </span>
          </Link>
        );
      })}
    </section>
  );
}

function activityText(a) {
  if (a.kind === "request") return `${a.reference} ${a.type} · ${a.user}`;
  const name = a.item.name;
  const qty = fmt(Math.abs(a.qty));
  if (a.type === "issue") return `Issued ${qty} · ${name}${a.reference ? ` · ${a.reference}` : ""}`;
  if (a.type === "receipt") return `Received ${qty} · ${name}${a.reference ? ` · ${a.reference}` : ""}`;
  if (a.type === "opening") return `Opening stock ${qty} · ${name}`;
  return `Adjusted ${a.qty > 0 ? "+" : "−"}${qty} · ${name}`;
}

function activityTarget(a) {
  if (a.reference_type === "request") return `/purchasing/${a.reference_id}`;
  if (a.reference_type === "batch") return `/batches/${a.reference_id}`;
  return a.item ? `/stock/${a.item.id}` : "/";
}

const ACTIVITY_ICON = { receipt: ["recv", "recv"], issue: ["issue", ""], adjustment: ["doc", ""],
                        opening: ["recv", "recv"] };

function Feed({ rows }) {
  return (
    <ul className="feed">
      {rows.slice(0, 6).map((a, i) => {
        const [icon, tone] = a.kind === "request" ? ["doc", "req"] : ACTIVITY_ICON[a.type];
        return (
          <li key={`${a.created_at}${i}`} className={tone ? `ev-${tone}` : ""}>
            <span className="ei"><Icon name={icon} size={16} /></span>
            <Link className="et" to={activityTarget(a)}>{activityText(a)}</Link>
            <time>{timeAgo(a.created_at)}</time>
          </li>
        );
      })}
    </ul>
  );
}

function Deliveries({ data, days }) {
  return (
    <section className="panel s4">
      <div className="ph"><h2>Incoming deliveries<span className="ahead">{AHEAD[days]}</span></h2>
        <SeeReceiving /></div>
      <div className="dl-sum">
        <div><b className="num">{fmt(data.due)}</b><span>Due</span></div>
        <div><b className={`num ${data.overdue ? "bad" : ""}`}>{fmt(data.overdue)}</b><span>Overdue</span></div>
        <div><b className={`num ${data.at_risk ? "bad" : ""}`}>{fmt(data.at_risk)}</b><span>Will run out first</span></div>
      </div>
      {data.items.length === 0 ? <Empty>Nothing is due</Empty> : data.items.map((r) => (
        <Link key={r.po_id} className="orow" to={`/purchasing/${r.request_id}`}>
          <span className="an"><b>{r.first_part}{r.parts > 1 ? ` +${r.parts - 1}` : ""}</b>
            <small className="plain">{r.number} · {r.supplier} · {fmt(r.units)} units</small></span>
          <span className="oc">
            {r.overdue ? <Chip cls="out" label="Overdue" /> : r.at_risk ? <Chip cls="low" label="At risk" /> : null}
            <small>{dateShort(r.promised_date)}</small></span>
        </Link>))}
    </section>
  );
}

export default function Dashboard() {
  const { user } = useAuth();
  const [period, setPeriod] = useState("7");
  const dash = useApi("/api/dashboard", { period });
  const batches = useApi("/api/batches", { page_size: 1 });

  return (
    <Async state={dash}>
      {(d) => {
        const parts = d.division_health.reduce((n, x) => n + x.parts, 0);
        return (
          <>
            <div className="toolbar pbar">
              <span className="lbl">Looking ahead</span>
              <Seg label="Period" value={period} onChange={setPeriod} options={PERIODS} />
            </div>
            <div className="kpis">
              <Kpi tone="out" label="Out of stock" value={d.counts.out_items} to="/stock?status=out"
                   note={`${fmt(d.now_counts.out_items)} out now · of ${plural(parts, "part")}`} />
              <Kpi tone="low" label="Low" value={d.counts.low_items} to="/stock?status=low"
                   note={`${fmt(d.now_counts.low_items)} low now · of ${plural(parts, "part")}`} />
              <Kpi tone="ok" label="In stock" value={d.counts.in_stock_items} to="/stock?status=ok"
                   note={`${fmt(d.counts.cover_3plus_items)} cover 3 months or more`} />
              <Kpi tone="req" label="Open requisitions now" value={d.counts.open_requests}
                   to={seesBuying(user.role) ? "/purchasing" : "/stock-forecast"}
                   note={`${d.requests_by_status.requested} being bought · ${d.requests_by_status.ordered} on order`} />
              <Kpi tone="prod" label="In production now" value={d.counts.batches_in_production}
                   to="/batches?status=in_production"
                   note={`${batches.data?.counts.planned ?? 0} planned`} />
            </div>
            <Divisions rows={d.division_health} days={period} until={d.until} />
            <div className="grid mb">
              <NeedsAttention days={period} />
              <div className="col s4"><OrdersDue orders={d.orders_due} summary={d.orders_summary} days={period} /></div>
            </div>
            <div className="grid">
              <Deliveries data={d.deliveries} days={period} />
              <section className="panel s8"><div className="ph"><h2>Recent activity</h2></div>
                {d.recent_activity.length ? <Feed rows={d.recent_activity} /> : <Empty>No activity yet</Empty>}
              </section>
            </div>
          </>
        );
      }}
    </Async>
  );
}
