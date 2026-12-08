import { useState } from "react";
import { Link } from "react-router-dom";
import { Async, Empty, Pager } from "../components/ui";
import { useApi } from "../hooks";
import { dateShort, fmt } from "../lib/format";

const PAGE_SIZE = 15;

/** Finished products on hand: completed batches less what has been dispatched. */
export default function FinishedGoods() {
  const state = useApi("/api/products/finished-stock");
  const [page, setPage] = useState(1);
  return (
    <section className="panel flush">
      <Async state={state}>
        {(rows) => rows.length === 0 ? <Empty>Nothing has been produced yet</Empty> : (
          <>
            <table className="dense">
              <thead><tr><th>Product</th><th className="n c-min">Made</th><th className="n c-min">Dispatched</th>
                <th className="n">In stock</th><th className="n">Waiting to go</th><th className="n c-un">Not tied to an order</th><th className="c-cr">Last made</th></tr></thead>
              <tbody>
                {rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE).map((r) => (
                  <tr key={r.product_id}>
                    <td className="nm"><b>{r.name}</b><small className="plain">{r.code} · {r.division}</small></td>
                    <td className="n mu c-min">{fmt(r.made)}</td>
                    <td className="n mu c-min">{fmt(r.dispatched)}</td>
                    <td className="n"><b>{fmt(r.in_stock)}</b></td>
                    <td className="n">{r.waiting_dispatch ? <Link to="/orders?status=ready">{fmt(r.waiting_dispatch)}</Link> : "–"}
                      {r.ready_orders.length > 0 && <small className="plain">{r.ready_orders.join(", ")}</small>}</td>
                    <td className="n mu c-un">{fmt(r.free)}</td>
                    <td className="mu c-cr">{r.last_made ? dateShort(r.last_made) : "–"}</td>
                  </tr>))}
              </tbody>
            </table>
            <Pager total={rows.length} size={PAGE_SIZE} page={page} onPage={setPage} />
          </>)}
      </Async>
    </section>
  );
}
