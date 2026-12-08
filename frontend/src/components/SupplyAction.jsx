import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import { api, errorText } from "../lib/api";
import { dateShort, fmt } from "../lib/format";
import { stageChip } from "../lib/status";
import { useApp } from "../state";
import { Modal } from "./ui";
import Breakdown from "./Breakdown";

/** Raises the requisition for one short part, at the quantity the Shortfalls page shows. */
function RaiseModal({ itemId, name, supply, onClose }) {
  const { can } = useAuth();
  const { bump, toast } = useApp();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const buys = can("manage_rfq");
  const submit = async () => {
    setBusy(true);
    try {
      const made = await api.post("/api/purchasing/shortfalls/raise", { quantities: { [itemId]: supply.buy_qty }, months: 3 });
      bump();
      toast(`${made.number} raised`);
      onClose();
      if (buys) navigate(`/purchasing/${made.id}`);
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };
  return (
    <Modal title={`${buys ? "Buy" : "Request"} ${name}`} onClose={onClose} onSubmit={submit}
           submitLabel={`${buys ? "Buy" : "Request"} ${fmt(supply.buy_qty)}`} busy={busy} error={error}>
      <Breakdown p={supply} buy={supply.buy_qty} />
    </Modal>
  );
}

/** What is being done about a short part: the open purchase, or one button to buy or ask
 * for it. */
export default function SupplyAction({ itemId, name, supply, button = "btn s" }) {
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const { purchase, buy_qty: qty, make_in_house: make } = supply;
  const stop = (e) => e.stopPropagation();
  return (
    <span className="supply-a" onClick={stop} onKeyDown={stop} role="presentation">
      {purchase && (
        <Link className="supply-s" to={`/purchasing/${purchase.id}`}>
          <b>{purchase.number}</b>
          <small>{stageChip(purchase.stage).label}{purchase.expected ? ` · due ${dateShort(purchase.expected)}` : ""}</small>
        </Link>)}
      {qty > 0 && (make
        ? <span className="supply-m">Make {fmt(qty)}</span>
        : can("raise_request") && (
          <button type="button" className={button} onClick={() => setOpen(true)}>
            {can("manage_rfq") ? "Buy" : "Request"} {fmt(qty)}{purchase ? " more" : ""}</button>))}
      {open && <RaiseModal itemId={itemId} name={name} supply={supply} onClose={() => setOpen(false)} />}
    </span>
  );
}
