import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth";
import { AdjustModal, MinLevelModal, OpeningModal } from "../components/ItemModals";
import LevelChart from "../components/LevelChart";
import { Async, Chip, Empty, Field, Modal } from "../components/ui";
import { Icon } from "../icons";
import { useApi } from "../hooks";
import { api, errorText } from "../lib/api";
import {
  coverText, coverUntil, dateShort, dateTime, daysText, daysUntil, fmt, istDay, plural, runOutDate,
  urgency,
} from "../lib/format";
import { kindLabel, stageChip, stockChip } from "../lib/status";
import AgreedPrices from "../components/AgreedPrices";
import Breakdown from "../components/Breakdown";
import MarketWarning from "../components/MarketWarning";
import PartAlternatives from "../components/PartAlternatives";
import { CrumbLeaf } from "../components/Crumbs";
import SupplyAction from "../components/SupplyAction";
import { useApp } from "../state";

/** The products this part goes into, and (for a sub-assembly) the parts it is made from. */
function Bom({ item }) {
  const used = useApi(`/api/bom/used-in/${item.id}`);
  const made = useApi(`/api/bom/assembly/${item.id}`);
  const products = used.data?.products || [];
  const parts = made.data?.parts || [];
  if (!products.length && !parts.length) return null;
  return (
    <section className="panel mb">
      <div className="ph"><h2>Bill of materials</h2></div>
      <div className="bomx">
        {products.length > 0 && (
          <div>
            <small className="lab">Used in</small>
            {products.map((p) => (
              <Link key={`${p.id}${p.via}`} className="bomr" to={`/bom?product=${p.id}`}>
                <span>{p.name}{p.via ? <small className="plain"> via {p.via}</small> : null}</span>
                <b className="num">{p.qty_per_unit} per unit</b></Link>))}
          </div>)}
        {parts.length > 0 && (
          <div>
            <small className="lab">Made from</small>
            {parts.map((c) => (
              <Link key={c.item.id} className="bomr" to={`/stock/${c.item.id}`}>
                <span>{c.item.name}<small className="plain"> {c.on_hand} on hand</small></span>
                <b className="num">{c.qty_per_unit} per unit</b></Link>))}
          </div>)}
      </div>
    </section>
  );
}

/** The price per unit over time, and a way to record a supplier's new price. */
function Prices({ item }) {
  const { can } = useAuth();
  const { bump, toast } = useApp();
  const state = useApi(`/api/stock/${item.id}/prices`);
  const [open, setOpen] = useState(false);
  const [price, setPrice] = useState("");
  const [day, setDay] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const rows = state.data || [];
  const SOURCE = { request: "Ordered", quote: "Quote" };
  const submit = async () => {
    const n = Number(price);
    if (!(n > 0)) { setError("Enter a price above zero."); return; }
    setBusy(true);
    try {
      await api.post(`/api/stock/${item.id}/prices`, { unit_price: n, effective_date: day || null, note: note.trim() || null });
      bump();
      toast("Price recorded");
      setOpen(false);
      setPrice(""); setDay(""); setNote(""); setError("");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  if (!rows.length && !can("record_price")) return null;
  return (
    <section className="panel mb">
      <div className="ph"><h2>Price per unit</h2>
        {can("record_price") && <button type="button" className="btn s" onClick={() => setOpen(true)}>Record price</button>}</div>
      {rows.length === 0 ? <p className="mu">No price recorded yet.</p> : (
        <div className="bomx">
          <div>
            {rows.slice(0, 6).map((r, i) => (
              <div key={i} className="bomr"><span>{dateShort(r.effective_date)} · {SOURCE[r.source]}{r.note ? ` · ${r.note}` : ""}</span>
                <b className="num">{r.unit_price}</b></div>))}
          </div>
        </div>)}
      {open && (
        <Modal title={`Price of ${item.name}`} onClose={() => setOpen(false)} onSubmit={submit}
               submitLabel="Record price" busy={busy} error={error}>
          <Field label="Price per unit"><input type="text" inputMode="decimal" value={price}
                                               onChange={(e) => setPrice(e.target.value)} /></Field>
          <Field label="From date"><input type="date" value={day} onChange={(e) => setDay(e.target.value)} /></Field>
          <Field label="Note"><input type="text" value={note} maxLength={300} placeholder="Optional"
                                    onChange={(e) => setNote(e.target.value)} /></Field>
        </Modal>)}
    </section>
  );
}

const SUM = (rows, key) => rows.reduce((n, r) => n + r[key], 0);

function NeedRows({ rows, label }) {
  return (
    <>
      {rows.map((row) => {
        const days = row.due_date ? daysUntil(row.due_date) : null;
        return (
          <tr key={`${row.kind}${row.ref_id}`}>
            <td className="nm"><b><Link className="et" to={`/${row.kind === "order" ? "orders" : "batches"}/${row.ref_id}`}>{row.ref}</Link></b>
              <small className="plain">{row.customer} · {row.product} × {fmt(row.qty)}</small></td>
            <td className="nm">{days === null ? <span className="mu">Not scheduled</span> : (
              <><b className={`due ${days < 0 ? "over" : ""}`}>{dateShort(row.due_date)}</b>
                <small className="plain">{days < 0 ? `${-days} d overdue` : days === 0 ? "Today" : `in ${days} d`}</small></>)}</td>
            <td className="n"><b>{fmt(row.needed)}</b></td>
            <td className="n mu c-xs">{row.from_stock ? fmt(row.from_stock) : "–"}</td>
            <td className="n mu c-xs">{row.from_incoming ? <>{fmt(row.from_incoming)}<small className={`plain ${row.late ? "due over" : ""}`}>{row.late ? "arrives after due, " : "by "}{dateShort(row.arrives)}</small></> : "–"}</td>
            <td className={`n ${row.short ? "due over" : "mu"}`}>{row.short ? fmt(row.short) : "–"}</td>
          </tr>);
      })}
      <tr className="tot"><td colSpan={2}>{label}</td><td className="n">{fmt(SUM(rows, "needed"))}</td>
        <td className="n c-xs">{fmt(SUM(rows, "from_stock"))}</td><td className="n c-xs">{fmt(SUM(rows, "from_incoming"))}</td>
        <td className="n">{fmt(SUM(rows, "short"))}</td></tr>
    </>
  );
}

function NeededFor({ item }) {
  const s = item.supply;
  const until = dateShort(s.until);
  const inside = item.needed_for.filter((r) => r.in_period);
  const later = item.needed_for.filter((r) => !r.in_period);
  const late = inside.filter((r) => r.late).length;
  return (
    <section className="panel mb">
      <div className="ph"><h2>Needed by {until}</h2>
        <b className={s.short || late ? "s-out" : "s-ok"}>{s.short ? `Short ${fmt(s.short)}`
          : late ? `Covered, but ${plural(late, "order")} would get it late` : "Covered"}</b></div>
      {item.dated && <Breakdown p={item.dated} title={`As on the dashboard, to ${dateShort(item.dated.until)}`} />}
      <Breakdown p={s} buy={s.buy_qty} make={s.make_in_house} title={item.dated ? "Planning period" : undefined} />
      {item.needed_for.length === 0 ? <p className="mu">No open orders or batches need this item.</p> : (
        <table className="dense">
          <thead><tr><th>For</th><th>Due</th><th className="n">Needs</th><th className="n c-xs">From stock</th>
            <th className="n c-xs">From incoming</th><th className="n">Short</th></tr></thead>
          <tbody>
            {inside.length > 0 && <NeedRows rows={inside} label={`Total by ${until}`} />}
            {later.length > 0 && <NeedRows rows={later} label={`Total after ${until}`} />}
          </tbody>
        </table>)}
    </section>
  );
}

function Incoming({ rows }) {
  if (!rows.length) return null;
  return (
    <section className="panel mb">
      <div className="ph"><h2>Incoming</h2><span className="mu">{fmt(SUM(rows, "qty"))} in all</span></div>
      <table className="dense">
        <thead><tr><th>Number</th><th>Status</th><th>Expected</th><th className="n">Quantity</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.number}-${r.expected}-${r.qty}`}>
              <td><Link className="code" to={`/purchasing/${r.request_id}`}>{r.number}</Link></td>
              <td>{r.kind === "ordered" ? "Ordered" : "Requested, no PO yet"}</td>
              <td>{r.kind === "ordered" ? "" : "Earliest "}{dateShort(r.expected)}</td>
              <td className="n"><b>{fmt(r.qty)}</b></td>
            </tr>))}
        </tbody>
      </table>
    </section>
  );
}

function Ledger({ rows }) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, 10);
  return (
    <section className="panel mb"><div className="ph"><h2>Ledger</h2>
      {rows.length > 10 && <button type="button" className="btn s" onClick={() => setAll(!all)}>
        {all ? "Show fewer" : `Show all ${rows.length}`}</button>}</div>
      {rows.length === 0 ? <Empty>No movements</Empty> : (
        <table>
          <thead><tr><th>Date</th><th>Type</th><th className="n">Qty</th><th className="n c-xs">Balance</th>
            <th className="c-xs">Reference</th><th className="hide-n">User</th></tr></thead>
          <tbody>
            {shown.map((row) => (
              <tr key={row.id}>
                <td>{dateTime(row.created_at)}</td>
                <td className="cap">{row.type}</td>
                <td className={`n ${row.qty > 0 ? "pos" : ""}`}>{row.qty > 0 ? "+" : "−"}{fmt(Math.abs(row.qty))}</td>
                <td className="n c-xs">{fmt(row.balance)}</td>
                <td className="code c-xs" title={row.reason || undefined}>{row.reference || row.reason || "–"}</td>
                <td className="mu hide-n">{row.user}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function Detail({ item }) {
  const { can } = useAuth();
  const [modal, setModal] = useState(null);
  const open = item.open_requests;
  const hot = item.on_hand === 0 ? "u1" : item.days_left === null ? "" : urgency(item.days_left) === "u3" ? "" : urgency(item.days_left);
  const receipts = item.ledger.filter((r) => r.type === "receipt")
    .map((r) => ({ date: istDay(r.created_at), qty: r.qty }));

  return (
    <>
      <CrumbLeaf label={item.name} />
      <header className="dh3">
        <div><small className="code">{item.code} · {item.division}</small><h2>{item.name}</h2>
          <div className="dsub"><Chip {...stockChip(item.status)} /><span className="mu">{kindLabel(item.kind)}</span>
            <span className="mu">{item.supplier.name}</span></div></div>
        <div className="da">
          <SupplyAction itemId={item.id} name={item.name} supply={item.supply} button="btn p" />
          {can("adjust_stock") && <button type="button" className="btn" onClick={() => setModal("adjust")}>Adjust</button>}
          {can("edit_min_level") && <button type="button" className="btn" onClick={() => setModal("min")}>Min level</button>}
          {can("enter_opening_stock") && item.ledger.length === 0 && (
            <button type="button" className="btn" onClick={() => setModal("opening")}>Opening stock</button>)}
        </div>
      </header>

      <dl className="hf">
        <div className={hot}><dd className="num">{item.on_hand === 0 ? "Out" : item.days_left === null ? "–" : <>{daysText(item.days_left)}<i>days</i></>}</dd>
          <dt>Stock left<small>{item.on_hand === 0 ? "No stock" : item.days_left === null ? "No recent use" : `Runs out ${runOutDate(item.days_left)}`}</small></dt></div>
        <div><dd className="num">{fmt(item.on_hand)}</dd><dt>On hand</dt></div>
        <div><dd className="num">{fmt(item.min_level)}</dd><dt>Min</dt></div>
        <div><dd className="num">{fmt(SUM(item.incoming.filter((r) => r.kind === "requested"), "qty"))}</dd><dt>Requested</dt></div>
        <div><dd className="num">{fmt(SUM(item.incoming.filter((r) => r.kind === "ordered"), "qty"))}</dd><dt>Ordered</dt></div>
      </dl>

      <MarketWarning itemIds={[item.id]} />
      <NeededFor item={item} />
      <Incoming rows={item.incoming} />
      <Bom item={item} />
      <PartAlternatives item={item} />
      <AgreedPrices item={item} />
      <Prices item={item} />

      <div className="grid mb">
        <section className="panel s8"><div className="ph"><h2>Stock level</h2>
          <div className="lg"><span>30 days and 14 projected</span></div></div>
          <LevelChart item={item} receipts={receipts} /></section>
        <aside className="panel s4 facts"><div className="ph"><h2>Details</h2></div>
          <dl>
            <div><dt>Division</dt><dd>{item.division}</dd></div>
            <div><dt>Type</dt><dd>{kindLabel(item.kind)}</dd></div>
            <div><dt>Vendor</dt><dd>{item.supplier.name}</dd></div>
            {item.origin && <div><dt>Import or local</dt><dd className="cap">{item.origin}</dd></div>}
            <div><dt>Cover</dt><dd>{item.cover_months === null ? "–" : `${coverText(item.cover_months)} · to ${coverUntil(item.cover_months)}`}</dd></div>
            {item.customer && <div><dt>Customer</dt><dd>{item.customer}</dd></div>}
            {item.raw_material && <div><dt>Raw material</dt><dd>{item.raw_material}</dd></div>}
            {item.cavity !== null && <div><dt>Cavity</dt><dd className="num">{item.cavity}</dd></div>}
            {item.cycle_seconds !== null && <div><dt>Cycle</dt><dd className="num">{item.cycle_seconds} s</dd></div>}
            {item.machine_tonnes !== null && <div><dt>Machine</dt><dd className="num">{item.machine_tonnes} T</dd></div>}
            {item.shot_weight !== null && <div><dt>Shot weight</dt><dd className="num">{item.shot_weight} g</dd></div>}
            {item.runner_weight !== null && <div><dt>Runner weight</dt><dd className="num">{item.runner_weight} g</dd></div>}
            <div><dt>Used per day</dt><dd className="num">{item.daily_use === null ? "–" : `${fmt(Math.round(item.daily_use))} ${item.uom}`}</dd></div>
            <div><dt>Last receipt</dt><dd>{item.last_receipt ? `${dateShort(item.last_receipt.created_at)} · +${fmt(item.last_receipt.qty)}` : "None"}</dd></div>
            <div><dt>Last issue</dt><dd>{item.last_issue ? `${dateShort(item.last_issue.created_at)} · ${fmt(item.last_issue.qty)}` : "None"}</dd></div>
            <div><dt>Open requisition</dt><dd>{open.length === 0 ? "None" : open.map((r) => (
              <span key={r.id}><Link className="code" to={`/purchasing/${r.id}`}>{r.number}</Link> <Chip {...stageChip(r.stage)} /> </span>))}</dd></div>
          </dl></aside>
      </div>

      <Ledger rows={item.ledger} />

      {item.min_level_history.length > 0 && (
        <section className="panel"><div className="ph"><h2>Min level history</h2></div>
          <table>
            <thead><tr><th>Date</th><th className="n">From</th><th className="n">To</th><th>Reason</th>
              <th className="hide-n">User</th></tr></thead>
            <tbody>
              {item.min_level_history.map((c) => (
                <tr key={c.id}><td>{dateTime(c.created_at)}</td><td className="n mu">{fmt(c.old_level)}</td>
                  <td className="n"><b>{fmt(c.new_level)}</b></td><td className="nm">{c.reason}</td>
                  <td className="mu hide-n">{c.user}</td></tr>
              ))}
            </tbody>
          </table></section>
      )}

      {modal === "adjust" && <AdjustModal item={item} onClose={() => setModal(null)} />}
      {modal === "min" && <MinLevelModal item={item} onClose={() => setModal(null)} />}
      {modal === "opening" && <OpeningModal item={item} onClose={() => setModal(null)} />}
    </>
  );
}

export default function Item() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const state = useApi(`/api/stock/${id}`, { days: params.get("days") || undefined });
  if (state.error?.status === 404) {
    return (<><CrumbLeaf label="Not found" /><Empty>Item not found</Empty></>);
  }
  return <Async state={state}>{(item) => <Detail item={item} />}</Async>;
}
