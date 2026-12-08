import { Link } from "react-router-dom";
import { useApi } from "../hooks";
import { dateShort, fmt, plural, rupees } from "../lib/format";
import AlternativeCard, { ALT_STATE } from "./AlternativeCard";
import { Chip } from "./ui";

/** On a requisition: waiting for the original part against using an alternative. */
export default function RequestAlternatives({ requestId }) {
  const state = useApi(`/api/alternatives/requests/${requestId}`);
  const rows = state.data || [];
  if (!rows.length) return null;
  return rows.map((r) => (
    <section key={r.item_id} className="panel mb">
      <div className="ph"><h2>Original or alternative: {r.item}</h2>
        {r.late_orders.length > 0 && <span className="mu">{plural(new Set(r.late_orders.map((o) => o.order_id)).size, "order")} will not have it in time</span>}</div>
      <table className="dense">
        <thead><tr><th>Choice</th><th>How</th><th>Ready</th><th className="n">Price per unit</th><th>Can it be used now?</th></tr></thead>
        <tbody>
          <tr><td className="nm"><b>{r.item}</b><small className="plain">Original, {fmt(r.qty)} asked for</small></td>
            <td>{r.original.how}</td><td>{dateShort(r.original.ready)}</td>
            <td className="n">{r.original.unit_price ? rupees(r.original.unit_price) : "–"}</td><td><Chip cls="ok" label="Yes" /></td></tr>
          {r.alternatives.map((a) => (
            <tr key={a.id}><td className="nm"><b>{a.alternative}</b><small className="plain">For {a.product}</small></td>
              <td>{a.supply.how}</td><td>{dateShort(a.supply.ready)}</td>
              <td className="n">{a.supply.unit_price ? rupees(a.supply.unit_price) : "–"}</td>
              <td>{a.state === "approved" ? <Chip cls="ok" label="Yes" /> : <><Chip cls={ALT_STATE[a.state][0]} label="Not yet" /><small className="plain">{ALT_STATE[a.state][1]}</small></>}</td></tr>))}
        </tbody>
      </table>
      {r.alternatives.length === 0 && (
        <p className="mu">No alternative is recorded. {r.has_specs ? "No part with comparable specifications passes." : "Engineering has not recorded this part's specifications."} <Link className="et" to={`/stock/${r.item_id}`}>Open the part</Link></p>)}
      {r.alternatives.map((a) => <AlternativeCard key={a.id} a={a} />)}
    </section>));
}
