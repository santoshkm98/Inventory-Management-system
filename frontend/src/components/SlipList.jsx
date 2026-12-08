import { Link } from "react-router-dom";
import { dateShort } from "../lib/format";

/** The customer orders a vendor's news hurts, and why. */
export default function SlipList({ rows, onOpen }) {
  return rows.map((o) => (
    <Link key={o.id} className="slip" to={`/orders/${o.id}`} onClick={onOpen}>
      <span><b>{o.number}</b> {o.customer} · due {dateShort(o.due_date)}</span>
      {o.reasons.map((r) => <small key={r}>{r}</small>)}
    </Link>));
}

export const slipTitle = (n) => (n === 1 ? "1 customer order is" : `${n} customer orders are`);
