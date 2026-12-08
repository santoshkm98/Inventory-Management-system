import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../lib/api";
import { plural } from "../lib/format";
import { Letter } from "../pages/Negotiation";
import { Empty } from "./ui";
import AiChip from "./AiChip";

/** Every message that is due to a vendor: reminders for quotes not received, and chasers for
 * late deliveries. */
export function dueFollowUps(noReply = [], risks = []) {
  const reminders = noReply.map((r) => ({
    key: `r${r.rfq_id}`, to: r.supplier, about: `${r.number}: quote ${plural(r.days_overdue, "day")} late`,
    path: `/api/purchasing/rfqs/${r.rfq_id}/reminder` }));
  const chasers = [...new Map(risks.map((r) => [r.po_id, r])).values()].map((r) => ({
    key: `c${r.po_id}`, to: r.supplier, about: `${r.po_number}: ${r.name}`,
    path: `/api/purchasing/orders/${r.po_id}/chase` }));
  return [...reminders, ...chasers];
}

/** They are drafted one after another. It sends nothing: each is checked and sent by
 * the buyer from their own mail. */
export default function FollowUpsModal({ items, onClose }) {
  const [drafts, setDrafts] = useState({});
  const [done, setDone] = useState(0);
  const list = useRef(items);

  useEffect(() => {
    let live = true;
    (async () => {
      for (const item of list.current) {
        let result;
        try { result = await api.post(item.path, {}); } catch (e) { result = { error: errorText(e) }; }
        if (!live) return;
        setDrafts((d) => ({ ...d, [item.key]: result }));
        setDone((n) => n + 1);
      }
    })();
    return () => { live = false; };
  }, []);

  const all = list.current.length;
  return (
    <div className="pal" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide" role="dialog" aria-modal="true" aria-label="Follow-ups">
        <div className="ph"><h2>Follow-ups</h2>
          <span className="by"><span className="mu" role="status">{done < all ? `Writing ${done + 1} of ${all}` : `${plural(all, "draft")} ready to check`}</span>
            <button type="button" className="btn s" onClick={onClose}>Close</button></span></div>
        <div className="fups">
          {list.current.map((item) => {
            const draft = drafts[item.key];
            return (
              <section key={item.key} className="fup">
                <h3>{item.to}<small>{item.about}</small>{draft && !draft.error && <AiChip />}</h3>
                {!draft ? <Empty>Waiting</Empty> : draft.error ? <p className="bad" role="alert">{draft.error}</p> : (
                  <>
                    <Letter subject={draft.subject} body={draft.body} />
                    {draft.unverified?.length > 0 && <p className="bad" role="alert">Check these figures, they are not in the data: {draft.unverified.join(", ")}</p>}
                  </>)}
              </section>);
          })}
        </div>
      </div>
    </div>
  );
}
