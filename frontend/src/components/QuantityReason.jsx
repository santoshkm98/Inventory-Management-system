import { useState } from "react";
import { Link } from "react-router-dom";
import { dateShort, fmt, plural } from "../lib/format";
import { NeedTable } from "../pages/Shortfalls";

const FIRST = 4;

function Fig({ v, label, tone = "" }) {
  return <div className={`cf ${tone}`}><b className="num">{fmt(v)}</b><span>{label}</span></div>;
}

const Op = ({ s }) => <i className="cop" aria-hidden="true">{s}</i>;

function Line({ line }) {
  const [all, setAll] = useState(false);
  const s = line.why.snapshot;
  const rows = line.why.orders;
  const ahead = rows.some((o) => o.kind === "forecast");
  const needed = rows.reduce((n, o) => n + o.needed, 0);
  const last = rows.map((o) => o.due_date).filter(Boolean).sort().at(-1);
  const spare = Math.max(0, s.on_hand + s.on_order - needed);
  return (
    <div className="why-line">
      <h3><Link className="et" to={`/stock/${line.item_id}`}>{line.name}</Link>
        <small className="plain">{line.code} · asking for {fmt(line.qty)} {line.uom}</small></h3>
      <div className="calc">
        {ahead ? (
          <div className="calc-row">
            <Fig v={s.short_for_orders} label="Short before the forecast" /><Op s="+" />
            <Fig v={s.suggested_qty} label="Extra for expected demand" />
          </div>
        ) : (
          <>
            <div className="calc-row">
              <Fig v={needed} label={last ? `Orders need, up to ${dateShort(last)}` : "Orders need"} /><Op s="−" />
              <Fig v={s.on_hand} label="On hand" /><Op s="−" />
              <Fig v={s.on_order} label="Already coming" /><Op s="=" />
              <Fig v={s.short_for_orders} tone={s.short_for_orders ? "bad" : ""} label={s.short_for_orders || !spare ? "Short for orders" : `Short · ${fmt(spare)} spare`} />
            </div>
            <div className="calc-row">
              <Fig v={s.short_for_orders} label="Short for orders" /><Op s="+" />
              <Fig v={s.min_top_up} label={`To keep the minimum of ${fmt(s.min_level)}`} /><Op s="=" />
              <Fig v={s.suggested_qty} tone={line.qty === s.suggested_qty ? "key" : ""}
                   label={s.suggested_qty > s.short_for_orders + s.min_top_up ? "To buy, vendor minimum order" : "To buy"} />
              {line.qty !== s.suggested_qty && (<><Op s="→" /><Fig v={line.qty} label="Asked for" tone="key" /></>)}
            </div>
          </>)}
        <p className="mu calc-note">Figures as they were when this was raised.{s.short_date ? ` Stock first runs short on ${dateShort(s.short_date)}.` : ""}</p>
      </div>
      {rows.length > 0 && <NeedTable orders={all ? rows : rows.slice(0, FIRST)} />}
      {rows.length > FIRST && (
        <button type="button" className="btn s" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${plural(rows.length, "order")}`}</button>)}
    </div>
  );
}

/** Why each part is being bought, and in that quantity. Always open. */
export default function QuantityReason({ w }) {
  const calculated = w.lines.filter((l) => l.why?.snapshot);
  const entered = w.lines.filter((l) => !l.why?.snapshot);
  return (
    <section className="panel mb">
      <div className="ph"><h2>Why this quantity</h2></div>
      {calculated.map((l) => <Line key={l.id} line={l} />)}
      {entered.map((l) => (
        <div key={l.id} className="why-line">
          <h3>{l.name}<small className="plain">{l.code} · asking for {fmt(l.qty)} {l.uom}</small></h3>
          <p>Entered by {w.requested_by}{w.note ? `: ${w.note}` : ""}. This quantity was not calculated from orders.</p>
        </div>))}
    </section>
  );
}
