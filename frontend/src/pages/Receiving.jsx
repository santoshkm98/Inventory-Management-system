import { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth";
import { Async, Chip, Empty } from "../components/ui";
import { useApi } from "../hooks";
import { dateShort, fmt, plural } from "../lib/format";
import { DraftModal, ReceiveModal } from "./Purchasing";

/** Goods still due against purchase orders, soonest first. The store manager receives them here. */
export default function Receiving() {
  const { can } = useAuth();
  const list = useApi("/api/purchasing/receiving");
  const [dialog, setDialog] = useState(null);
  const [chase, setChase] = useState(null);
  const risks = useApi("/api/purchasing/risks");
  return (
    <>
      {risks.data && risks.data.length > 0 && (
        <section className="panel mb">
          <div className="ph"><h2>Delivery risks</h2><small className="plain">{plural(risks.data.length, "line")}</small></div>
          <table className="dense">
            <tbody>
              {risks.data.map((r) => (
                <tr key={`${r.po_id}-${r.item_id}`}>
                  <td className="code"><b>{r.po_number}</b><small className="plain">{r.supplier}</small></td>
                  <td className="nm"><b>{r.name}</b><small>{fmt(r.remaining)} due, expected {dateShort(r.promised_date)}</small></td>
                  <td>{r.days_overdue > 0 ? <Chip cls="out" label={`${r.days_overdue} d overdue`} />
                    : <Chip cls="low" label={`${r.days_without_stock} d without stock`} />}</td>
                  <td className="act">{can("use_agents") && <button type="button" className="btn s" onClick={() => setChase(r)}>Chase</button>}</td>
                </tr>))}
            </tbody>
          </table>
        </section>)}
    <section className="panel flush">
      <Async state={list}>
        {(rows) => rows.length === 0 ? <Empty>Nothing is waiting to be received</Empty> : (
          <table className="dense">
            <thead><tr><th>PO</th><th>Part</th><th className="c-sup">Vendor</th><th className="n">Due</th>
              <th className="n c-un">Ordered</th><th>Expected</th><th className="act" /></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td className="code"><b>{r.po_number}</b><small className="plain"><Link to={`/purchasing/${r.request_id}`}>{r.requisition}</Link></small></td>
                  <td className="nm"><b>{r.name}</b><small>{r.code}</small></td>
                  <td className="c-sup mu">{r.supplier}</td>
                  <td className="n"><b>{fmt(r.remaining)}</b></td>
                  <td className="n c-un mu">{fmt(r.qty)}</td>
                  <td>{r.overdue ? <Chip cls="out" label={`Overdue · ${dateShort(r.expected_date)}`} /> : <span className="mu">{dateShort(r.expected_date)}</span>}
                    <small className="plain">{r.send_state === "confirmed" ? "Confirmed by vendor" : r.send_state === "sent" ? "Not confirmed" : "Not sent to vendor"}</small></td>
                  <td className="act">{can("receive_goods") && (
                    <button type="button" className="btn s" onClick={() => setDialog(r)}>Receive</button>)}</td>
                </tr>))}
            </tbody>
          </table>)}
      </Async>
      {dialog && <ReceiveModal line={dialog} po={dialog.po_number} onClose={() => setDialog(null)} />}
    </section>
    {chase && <DraftModal title={`Chase ${chase.po_number}`} path={`/api/purchasing/orders/${chase.po_id}/chase`} onClose={() => setChase(null)} />}
    </>
  );
}
