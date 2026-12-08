import { useState } from "react";
import { useAuth } from "../auth";
import { useApi } from "../hooks";
import { api, errorText } from "../lib/api";
import { dateShort, fmt, rupees } from "../lib/format";
import { useApp } from "../state";
import { Chip, Field, Modal } from "./ui";

function RecordModal({ item, vendors, onClose }) {
  const { bump, toast } = useApp();
  const [form, setForm] = useState({ supplier: "", price: "", lead: "", moq: "", terms: "", until: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });
  const list = vendors;
  const chosen = form.supplier || list[0]?.supplier_id || "";

  const save = async () => {
    const price = Number(form.price);
    const lead = Number(form.lead);
    if (!(price > 0)) { setError("Enter a price above zero."); return; }
    if (form.lead.trim() === "" || !Number.isInteger(lead) || lead < 0) { setError("Enter the lead time in days."); return; }
    if (!form.until) { setError("Say until when the price holds."); return; }
    setBusy(true);
    try {
      await api.post(`/api/stock/${item.id}/agreed-prices`, {
        supplier_id: Number(chosen), unit_price: price, lead_time_days: lead, valid_until: form.until,
        moq: form.moq.trim() ? Number(form.moq) : null, payment_terms: form.terms.trim() || null,
      });
      bump();
      toast("Agreed price saved");
      onClose();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  return (
    <Modal title={`Agreed price for ${item.name}`} onClose={onClose} onSubmit={save} submitLabel="Save price" busy={busy} error={error}>
      <Field label="Vendor"><select value={chosen} onChange={set("supplier")}>
        {list.map((v) => <option key={v.supplier_id} value={v.supplier_id}>{v.name}</option>)}</select></Field>
      <Field label="Price per unit (₹)"><input type="text" inputMode="decimal" value={form.price} onChange={set("price")} /></Field>
      <Field label="Lead time (days)"><input type="text" inputMode="numeric" value={form.lead} onChange={set("lead")} /></Field>
      <Field label="Minimum order quantity"><input type="text" inputMode="numeric" value={form.moq} onChange={set("moq")} /></Field>
      <Field label="Payment terms"><input type="text" maxLength={120} value={form.terms} onChange={set("terms")} /></Field>
      <Field label="Valid until"><input type="date" value={form.until} onChange={set("until")} /></Field>
    </Modal>
  );
}

/** What vendors have agreed to charge for a part. A part with a valid price can be bought
 * without asking for quotes; approval is still needed. */
export default function AgreedPrices({ item }) {
  const { can } = useAuth();
  const state = useApi(`/api/stock/${item.id}/agreed-prices`, undefined, can("view_prices"));
  const [open, setOpen] = useState(false);
  if (!can("view_prices")) return null;
  const rows = state.data?.rows || [];
  if (!rows.length && !can("manage_rfq")) return null;
  return (
    <section className="panel mb">
      <div className="ph"><h2>Agreed prices</h2>
        {can("manage_rfq") && <button type="button" className="btn s" onClick={() => setOpen(true)}>Record agreed price</button>}</div>
      {rows.length === 0 ? <p className="mu">No agreed price. Buying this part needs quotes.</p> : (
        <table className="dense">
          <thead><tr><th>Vendor</th><th className="n">Price</th><th className="n c-min">Lead</th><th className="n c-min">Minimum</th><th>Valid until</th><th /></tr></thead>
          <tbody>
            {rows.slice(0, 5).map((r) => (
              <tr key={r.id}>
                <td className="nm"><b>{r.supplier}</b><small className="plain">Recorded by {r.recorded_by}</small></td>
                <td className="n"><b>{rupees(r.unit_price)}</b></td>
                <td className="n c-min">{r.lead_time_days} d</td>
                <td className="n c-min">{r.moq ? fmt(r.moq) : "–"}</td>
                <td>{dateShort(r.valid_until)}</td>
                <td>{r.active ? <Chip cls="ok" label="In force" /> : <Chip cls="r-cancelled" label="Ended" />}</td>
              </tr>))}
          </tbody>
        </table>)}
      {open && <RecordModal item={item} vendors={state.data?.vendors || []} onClose={() => setOpen(false)} />}
    </section>
  );
}
