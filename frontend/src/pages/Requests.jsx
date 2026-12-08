import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { CrumbLeaf } from "../components/Crumbs";
import { Async, Chip, Empty, Modal } from "../components/ui";
import { useApi } from "../hooks";
import { api, errorText } from "../lib/api";
import { dateShort, dateTime, fmt, plural } from "../lib/format";
import { stageChip } from "../lib/status";
import StepBar from "../components/StepBar";
import { phaseSteps } from "../lib/phases";
import { useApp } from "../state";

const VERB = { order: "marked Ordered", receive: "received", cancel: "cancelled", approve: "approved", reject: "rejected" };

/** Runs a request step and reports it. */
function useStep() {
  const { bump, toast } = useApp();
  return async (request, action) => {
    try {
      await api.post(`/api/requests/${request.id}/${action}`);
      bump();
      toast(`${request.number} ${VERB[action]}`);
      return true;
    } catch (e) {
      toast(errorText(e));
      return false;
    }
  };
}

function CancelModal({ request, onClose }) {
  const step = useStep();
  const [busy, setBusy] = useState(false);
  return (
    <Modal title={`Cancel ${request.number}?`} onClose={onClose} submitLabel="Cancel request" busy={busy}
           onSubmit={async () => { setBusy(true); const ok = await step(request, "cancel"); if (ok) onClose(); else setBusy(false); }}>
      <p>This request will be closed and its items are no longer counted as on order.</p>
    </Modal>
  );
}

export function RequestDetail() {
  const { id } = useParams();
  const step = useStep();
  const [cancelling, setCancelling] = useState(false);
  const state = useApi(`/api/requests/${id}`);
  if (state.error?.status === 404) {
    return (<><CrumbLeaf label="Not found" /><Empty>Requisition not found</Empty></>);
  }
  return (
    <Async state={state}>
      {(r) => {
        const closed = r.stage === "cancelled" || r.stage === "rejected";
        // the same four steps as the Buying screen, without prices
        const steps = phaseSteps({ stage: r.stage, history: r.history.map((h) => ({ ...h, user: h.user?.name || h.user })),
                                   requested_by: r.requested_by.name, created_at: r.created_at, orders: [] });
        const units = r.lines.reduce((n, l) => n + l.qty, 0);
        return (
          <>
            <CrumbLeaf label={r.number} />
            <header className="dh3">
              <div><small className="code">Requested by {r.requested_by.name} · {dateTime(r.created_at)}</small>
                <h2>{r.number}</h2>
                <div className="dsub"><Chip {...stageChip(r.stage)} />
                  <span className="why-pill">{r.purpose.order_id
                    ? <Link to={`/orders/${r.purpose.order_id}`}>{r.purpose.text}</Link> : r.purpose.text}</span>
                  <span className="mu">{plural(r.lines.length, "line")} · {fmt(units)} units</span></div>
                {r.note && <p className="mu" style={{ marginTop: 8 }}>{r.note}</p>}</div>
              <div className="da">
                {r.allowed_actions.includes("cancel") && <button type="button" className="btn d" onClick={() => setCancelling(true)}>Cancel request</button>}
              </div>
            </header>
            {!closed && <section className="panel mb"><StepBar steps={steps} /></section>}
            <div className="grid">
              <section className="panel s12"><div className="ph"><h2>Parts</h2></div>
                <table>
                  <thead><tr><th>Item</th><th className="c-sup">Supplier</th><th className="n">Quantity</th><th className="n c-min">On hand</th><th className="c-min">Promised</th></tr></thead>
                  <tbody>
                    {r.lines.map((l) => (
                      <tr key={l.id}>
                        <td className="nm"><b><Link className="et" to={`/stock/${l.item.id}`}>{l.item.name}</Link></b><small>{l.item.code}</small></td>
                        <td className="c-sup mu">{l.item.supplier}</td>
                        <td className="n"><b>{fmt(l.qty)}</b></td>
                        <td className="n mu c-min">{fmt(l.on_hand)}</td>
                        <td className="mu c-min">{l.promised_date || r.promised_date ? dateShort(l.promised_date || r.promised_date) : "–"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table></section>
            </div>
            {cancelling && <CancelModal request={r} onClose={() => setCancelling(false)} />}
          </>
        );
      }}
    </Async>
  );
}

