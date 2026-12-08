import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth";
import { Async, Chip, Empty, Field, Modal, Pager, Seg } from "../components/ui";
import { Icon } from "../icons";
import { useApi } from "../hooks";
import { CrumbLeaf } from "../components/Crumbs";
import { api, errorText } from "../lib/api";
import { dateShort, dateTime, dueLabel, fmt, plural } from "../lib/format";
import { coverChip, orderStateChip } from "../lib/status";
import { useApp } from "../state";
import StepBar from "../components/StepBar";
import SupplyAction from "../components/SupplyAction";

const PAGE_SIZE = 10;

/** The three things an order lets you do. The server decides who may. */
function useOrderActions() {
  const { bump, toast } = useApp();
  const run = async (call, message) => {
    try {
      const result = await call();
      bump();
      toast(message(result));
    } catch (e) {
      toast(errorText(e));
    }
  };
  return {
    batch: (o) => run(() => api.post(`/api/orders/${o.id}/batch`), (r) => `${r.batch.batch_no} created for ${o.number}`),
    close: (o) => run(() => api.post(`/api/orders/${o.id}/close`), () => `${o.number} closed`),
  };
}

const istToday = () => new Date(Date.now() + 5.5 * 3600 * 1000).toISOString().slice(0, 10);

/** What left for the customer, when and with whom. The full quantity closes the order. */
function DispatchModal({ order, onClose }) {
  const { bump, toast } = useApp();
  const left = order.qty - order.dispatched_qty;
  const [qty, setQty] = useState(String(left));
  const [date, setDate] = useState(istToday());
  const [transporter, setTransporter] = useState("");
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const [short, setShort] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const part = Number(qty) > 0 && Number(qty) < left;

  const submit = async () => {
    const n = Number(qty);
    if (!Number.isInteger(n) || n < 1) { setError("The quantity is a whole number from 1."); return; }
    if (!transporter.trim()) { setError("Say who is carrying the goods."); return; }
    if (part && short && !note.trim()) { setError("Give the reason no more will be sent."); return; }
    setBusy(true);
    try {
      await api.post(`/api/orders/${order.id}/dispatch`, {
        qty: n, dispatched_on: date, transporter: transporter.trim(),
        reference: reference.trim() || null, note: note.trim() || null, close_short: part && short,
      });
      bump();
      toast(`${order.number} dispatch saved`);
      onClose();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  return (
    <Modal title={`Dispatch ${order.number}`} onClose={onClose} onSubmit={submit} submitLabel="Save dispatch" busy={busy} error={error}>
      <p className="mu">{fmt(left)} of {fmt(order.qty)} still to send to {order.customer}</p>
      <Field label="Quantity sent"><input type="text" inputMode="numeric" value={qty} onChange={(e) => setQty(e.target.value)} /></Field>
      <Field label="Date it left"><input type="date" value={date} max={istToday()} onChange={(e) => setDate(e.target.value)} /></Field>
      <Field label="Transporter"><input type="text" maxLength={120} value={transporter} onChange={(e) => setTransporter(e.target.value)} /></Field>
      <Field label="Vehicle or docket number"><input type="text" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} /></Field>
      {part && <label className="chk"><input type="checkbox" checked={short} onChange={(e) => setShort(e.target.checked)} /> No more will be sent; close the order</label>}
      <Field label="Note"><input type="text" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
    </Modal>
  );
}

/** What happens to this order now, and who does it. */
function orderNext(o) {
  if (o.status === "received") {
    if (o.cover.state === "short") return ["Buy the missing parts", "Use the button beside each missing part", "/shortfalls", ""];
    if (o.cover.state === "waiting") return ["Wait for the parts on order to arrive", "Store Manager receives them", null, null];
    return ["All parts are here: create the batch", "Production", null, null];
  }
  if (o.status === "in_progress") return ["Make and complete the batch", "Production", o.batch ? `/batches/${o.batch.id}` : null, o.batch ? `Open ${o.batch.batch_no}` : null];
  if (o.status === "ready") return ["Dispatch to the customer", "Store Manager", null, null];
  return null;
}

/** The customer's receipt of one dispatched lot. */
function DueDateModal({ order, onClose }) {
  const { bump, toast } = useApp();
  const [day, setDay] = useState(order.due_date);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title={`New due date for ${order.number}`} onClose={onClose} submitLabel="Save new date" busy={busy} error={error}
           onSubmit={async () => {
             setBusy(true);
             try {
               await api.post(`/api/orders/${order.id}/due-date`, { due_date: day, reason });
               toast("Due date changed"); bump(); onClose();
             } catch (e) { setError(errorText(e)); setBusy(false); }
           }}>
      <Field label="New due date"><input type="date" value={day} onChange={(e) => setDay(e.target.value)} /></Field>
      <Field label="Reason and who agreed it"><input type="text" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
    </Modal>
  );
}

function DeliveryModal({ order, lot, onClose }) {
  const { bump, toast } = useApp();
  const [date, setDate] = useState(istToday());
  const [who, setWho] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title={`Confirm delivery for ${order.number}`} onClose={onClose} submitLabel="Save" busy={busy} error={error}
           onSubmit={async () => {
             if (!who.trim()) { setError("Say who received the goods."); return; }
             setBusy(true);
             try {
               await api.post(`/api/orders/dispatches/${lot.id}/delivered`, { delivered_on: date, received_by: who.trim(), note: note.trim() || null });
               bump();
               toast("Delivery confirmed");
               onClose();
             } catch (e) { setError(errorText(e)); setBusy(false); }
           }}>
      <p className="mu">{fmt(lot.qty)} units left on {dateShort(lot.dispatched_on)} with {lot.transporter}</p>
      <Field label="Date received"><input type="date" value={date} min={lot.dispatched_on} max={istToday()} onChange={(e) => setDate(e.target.value)} /></Field>
      <Field label="Received by"><input type="text" maxLength={120} value={who} onChange={(e) => setWho(e.target.value)} /></Field>
      <Field label="Note"><input type="text" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
    </Modal>
  );
}

function DueCell({ order }) {
  return (
    <>
      <b className={`due ${order.overdue ? "over" : ""}`}>{dateShort(order.due_date)}</b>
      <small className="plain">{dueLabel(order.days_to_due, order.status)}</small>
    </>
  );
}

export function Orders() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const actions = useOrderActions();
  const [sending, setSending] = useState(null);
  const [params, setParams] = useSearchParams();
  const status = params.get("status") || "all";
  const page = Number(params.get("page") || 1);
  const list = useApi("/api/orders", { status: status === "all" ? "" : status, page, page_size: PAGE_SIZE });
  const counts = list.data?.counts;
  const change = (next) => {
    const merged = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) { if (v) merged.set(k, v); else merged.delete(k); }
    setParams(merged, { replace: true });
  };
  const action = (o) => {
    if (o.status === "received" && o.cover.state === "short") {
      return ["See missing parts", () => navigate(`/orders/${o.id}`)];
    }
    if (o.status === "received" && o.cover.state === "ready" && can("create_batch_from_order")) {
      return ["Create batch", () => actions.batch(o)];
    }
    if (o.status === "ready" && can("dispatch_order")) return ["Dispatch", () => setSending(o)];
    return null;
  };

  return (
    <>
      <div className="toolbar">
        <Seg label="Status" value={status} onChange={(v) => change({ status: v === "all" ? "" : v, page: "" })}
             options={[["all", "All", counts?.all], ["received", "Received", counts?.received],
                       ["in_progress", "In progress", counts?.in_progress], ["ready", "Ready to dispatch", counts?.ready],
                       ["closed", "Dispatched and closed", counts?.closed]]} />
      </div>
      <section className="panel flush">
        <Async state={list}>
          {(data) => (
            <>
              <table className="dense">
                <thead><tr><th>Order</th><th className="c-sup">Product</th><th className="n c-min">Quantity</th><th>Due</th>
                  <th className="c-lvl">Stock cover</th><th className="c-days">Status</th><th className="act" /></tr></thead>
                <tbody>
                  {data.items.map((o) => {
                    const act = action(o);
                    return (
                      <tr key={o.id} className="r" tabIndex={0} onClick={() => navigate(`/orders/${o.id}`)}
                          onKeyDown={(e) => { if (e.key === "Enter") navigate(`/orders/${o.id}`); }}>
                        <td className="nm"><b>{o.number}</b><small className="plain">{o.customer}</small></td>
                        <td className="c-sup">{o.product.name}</td>
                        <td className="n c-min">{fmt(o.qty)}</td>
                        <td className="nm"><DueCell order={o} /></td>
                        <td className="c-lvl">{o.cover ? <Chip {...coverChip(o.cover)} /> : <span className="mu">–</span>}</td>
                        <td className="c-days"><Chip {...orderStateChip(o)} />
                          {o.dispatched_qty > 0 && <small className="plain">{o.status === "ready" ? `${fmt(o.dispatched_qty)} of ${fmt(o.qty)} sent` : `Left ${dateShort(o.dispatched_on)}`}</small>}</td>
                        <td className="act">{act && (
                          <button type="button" className="btn s"
                                  onClick={(e) => { e.stopPropagation(); act[1](); }}>{act[0]}</button>)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {data.items.length === 0 && <Empty>No orders</Empty>}
              <Pager total={data.total} size={PAGE_SIZE} page={page} onPage={(p) => change({ page: p === 1 ? "" : p })} />
            </>
          )}
        </Async>
      </section>
      {sending && <DispatchModal order={sending} onClose={() => setSending(null)} />}
    </>
  );
}

/** The whole life of a customer order on one line. */
function journey(o) {
  const at = Object.fromEntries(o.history.map((h) => [h.status, h]));
  const made = o.status === "ready" || o.status === "closed";
  const hasMaterial = o.status !== "received" || o.cover.state === "ready";
  const sent = o.status === "closed" || o.dispatched_qty >= o.qty;
  const state = (done, now) => (done ? "done" : now ? "now" : "todo");
  const missing = o.lines.filter((l) => l.to_request > 0).length;
  return [
    { key: "order", label: "Order", state: "done", note: dateShort(o.created_at.slice(0, 10)) },
    { key: "material", label: "Material", state: state(hasMaterial, true),
      note: hasMaterial ? "All parts in" : missing ? `${plural(missing, "part")} missing` : "On the way" },
    { key: "production", label: "Production", state: state(made, hasMaterial),
      note: at.ready ? `Made ${dateShort(at.ready.created_at.slice(0, 10))}` : o.batch ? o.batch.batch_no : null },
    { key: "dispatch", label: "Dispatch", state: state(sent, made),
      note: o.dispatched_qty ? `${fmt(o.dispatched_qty)} of ${fmt(o.qty)} sent` : null },
    { key: "delivered", label: "Delivered", state: state(Boolean(o.delivered_on), sent),
      note: o.delivered_on ? dateShort(o.delivered_on) : `Due ${dateShort(o.due_date)}` },
  ];
}

/** What keeps this order from being built, with what is being done and the one next action. */
const TONE = { waiting: "low", send: "r-requested", reply: "r-ordered", stuck: "out", trial: "r-cancelled",
               coming: "r-ordered" };

/** The purchases for this order that someone still has to act on, or is waiting for. */
function Waiting({ requests }) {
  const rows = requests.filter((r) => r.progress && TONE[r.progress.code]);
  if (!rows.length) return null;
  return (
    <section className="panel mb">
      {rows.map((r) => (
        <Link key={r.id} className="orow" to={`/purchasing/${r.id}`}>
          <span className="an"><b>{r.number}: {r.progress.title}</b>{r.progress.who && <small className="plain">{r.progress.who}</small>}</span>
          <Chip cls={TONE[r.progress.code]} label={r.progress.label} /></Link>))}
    </section>
  );
}

function MissingParts({ rows }) {
  return (
    <section className="panel mb">
      <div className="ph"><h2>Missing parts</h2><span className="mu">After orders due earlier have taken their share</span></div>
      <table className="dense">
        <thead><tr><th>Part</th><th className="n c-min">Needs</th><th className="n c-min">From stock</th><th className="n c-min">From incoming</th><th className="n">Short</th><th className="act">What is being done</th></tr></thead>
        <tbody>
          {rows.map((l) => (
            <tr key={l.item.id}>
              <td className="nm"><b><Link className="et" to={`/stock/${l.item.id}`}>{l.item.name}</Link></b><small>{l.item.code}</small>{l.instead_of && <small className="plain">Used instead of {l.instead_of}</small>}</td>
              <td className="n c-min">{fmt(l.needed)}</td>
              <td className="n mu c-min">{l.from_stock ? fmt(l.from_stock) : "–"}</td>
              <td className="n mu c-min">{l.from_incoming ? fmt(l.from_incoming) : "–"}</td>
              <td className="n due over"><b>{fmt(l.to_request)}</b></td>
              <td className="act"><span className="aa">
                {l.supply && (l.supply.purchase || l.supply.buy_qty > 0)
                  ? <SupplyAction itemId={l.item.id} name={l.item.name} supply={l.supply} button="btn s p" />
                  : <span className="mu">Not due to buy yet</span>}</span></td>
            </tr>))}
        </tbody>
      </table>
    </section>
  );
}

export function OrderDetail() {
  const { id } = useParams();
  const actions = useOrderActions();
  const auth = useAuth();
  const [moving, setMoving] = useState(false);
  const [sending, setSending] = useState(false);
  const [confirming, setConfirming] = useState(null);
  const state = useApi(`/api/orders/${id}`);
  if (state.error?.status === 404) {
    return (<><CrumbLeaf label="Not found" /><Empty>Order not found</Empty></>);
  }
  return (
    <Async state={state}>
      {(o) => {
        const received = o.status === "received";
        const short = o.lines.filter((l) => l.to_request > 0);
        const toRequest = o.lines.reduce((n, l) => n + l.to_request, 0);
        const hot = received && o.cover.state === "short" ? "u1" : received && o.cover.state === "waiting" ? "u2" : "";
        const can = (a) => o.allowed_actions.includes(a);
        return (
          <>
            <CrumbLeaf label={o.number} />
            <header className="dh3">
              <div><small className="code">{o.customer} · received {dateTime(o.created_at)}</small>
                <h2>{o.number}</h2>
                <div className="dsub"><Chip {...orderStateChip(o)} />{o.cover && <Chip {...coverChip(o.cover)} />}
                  <span className="mu">{o.product.name} × {fmt(o.qty)}</span></div></div>
              <div className="da">
                {received && o.cover.state !== "ready" && <button type="button" className="btn" disabled>Create batch</button>}
                {can("create_batch") && <button type="button" className="btn p" onClick={() => actions.batch(o)}>
                  <Icon name="plus" /> Create batch</button>}
                {o.status === "in_progress" && o.batch && <Link className="btn" to={`/batches/${o.batch.id}`}>View {o.batch.batch_no}</Link>}
                {can("dispatch") && <button type="button" className="btn p" onClick={() => setSending(true)}>Dispatch</button>}
                {can("close") && <button type="button" className="btn p" onClick={() => actions.close(o)}>Mark closed</button>}
              </div>
            </header>
            <section className="panel mb"><StepBar steps={journey(o)} /></section>
            <dl className="hf">
              <div className={hot}><dd className="num">{received ? short.length : "–"}</dd>
                <dt>Items short<small>{received ? `of ${o.lines.length} components` : "Stock check closed"}</small></dt></div>
              <div><dd className="num">{received ? fmt(toRequest) : "–"}</dd><dt>Units short</dt></div>
              <div><dd className="num">{fmt(o.qty)}</dd><dt>Quantity</dt></div>
              <div><dd className="num" style={{ fontSize: 28, lineHeight: 1.3 }}>{dateShort(o.due_date)}</dd>
                <dt>Due<small>{o.status === "closed" ? (o.delivered_on ? `Delivered ${dateShort(o.delivered_on)}` : o.dispatched_on ? `Dispatched ${dateShort(o.dispatched_on)}` : "Closed") : dueLabel(o.days_to_due, o.status)}</small></dt></div>
            </dl>
            {orderNext(o) && (
              <section className="panel mb next">
                <div><small className="lab">Next step</small><b>{orderNext(o)[0]}</b><span className="mu">{orderNext(o)[1]}</span></div>
                {orderNext(o)[2] && orderNext(o)[2] !== "/shortfalls" && <Link className="btn" to={orderNext(o)[2]}>{orderNext(o)[3]}</Link>}
              </section>)}
            {(o.date_changes?.length > 0 || can("change_date")) && (
              <section className="panel mb">
                <div className="ph"><h2>Due date</h2>
                  {can("change_date") && <button type="button" className="btn s" onClick={() => setMoving(true)}>Change due date</button>}</div>
                {o.date_changes?.length > 0
                  ? o.date_changes.map((c) => <p key={c.created_at} className="mu">Moved from {dateShort(c.old_date)} to {dateShort(c.new_date)} by {c.user}: {c.reason}</p>)
                  : <p className="mu">As agreed with the customer: {dateShort(o.due_date)}.</p>}
                {moving && <DueDateModal order={o} onClose={() => setMoving(false)} />}
              </section>)}
            {received && <Waiting requests={o.requests} />}
            {received && short.length > 0 && <MissingParts rows={short} />}
            {(o.status === "ready" || o.dispatches.length > 0) && (
              <section className="panel mb">
                <div className="ph"><h2>Dispatch</h2>
                  <span className="mu">{fmt(o.dispatched_qty)} of {fmt(o.qty)} sent{o.status === "ready" && o.ready_since ? ` · ready since ${dateShort(o.ready_since)}` : ""}</span></div>
                {o.dispatches.length === 0 ? <Empty>Nothing has been sent yet</Empty> : (
                  <table className="dense">
                    <thead><tr><th>Left on</th><th className="n">Quantity</th><th>Transporter</th><th className="c-min">Docket</th><th>Customer received</th></tr></thead>
                    <tbody>
                      {o.dispatches.map((d, i) => (
                        <tr key={`${d.dispatched_on}-${i}`}><td className="nm"><b>{dateShort(d.dispatched_on)}</b>
                          {d.dispatched_on > o.due_date && <small className="plain due over">After the due date</small>}</td>
                          <td className="n"><b>{fmt(d.qty)}</b></td>
                          <td>{d.transporter}{(d.note || d.closed_short) && <small className="plain">{d.closed_short ? "Closed short: " : ""}{d.note}</small>}</td>
                          <td className="mu c-min">{d.reference || "–"}</td>
                          <td>{d.delivered_on ? <><b>{dateShort(d.delivered_on)}</b><small className="plain">{d.received_by}{d.delivered_on > o.due_date ? " · after the due date" : ""}</small></>
                            : auth.can("dispatch_order") ? <button type="button" className="btn s" onClick={() => setConfirming(d)}>Confirm delivery</button>
                              : <span className="mu">Not confirmed</span>}</td></tr>))}
                    </tbody>
                  </table>)}
              </section>)}
            <div className="grid">
              <section className="panel s8">
                <div className="ph"><h2>{received ? "Stock cover" : "Components used"}</h2>
                  <span className="mu">{received ? "To build" : "Used to build"} {fmt(o.qty)} × {o.product.name} for {o.customer}</span></div>
                <table className="pvt">
                  <thead><tr><th>Item</th><th className="n">Needed</th>
                    {received ? <><th className="c-cv">Covered</th><th className="n c-min">From stock</th><th className="n c-un">From incoming</th><th className="n">Short</th></>
                      : <th className="n c-min">Per unit</th>}</tr></thead>
                  <tbody>
                    {o.lines.map((l) => received ? (
                      <tr key={l.item.id} className={l.to_request ? "" : "cov"}>
                        <td className="nm"><b><Link className="et" to={`/stock/${l.item.id}`}>{l.item.name}</Link></b><small>{l.item.code} · {l.per_unit} per unit</small>{l.instead_of && <small className="plain">Used instead of {l.instead_of}</small>}</td>
                        <td className="n">{fmt(l.needed)}</td>
                        <td className="c-cv"><span className="cb" role="img" aria-label={`${l.covered_pct}% covered`}><i style={{ width: `${l.covered_pct}%` }} /></span>
                          <span className="cp num">{l.covered_pct}%</span></td>
                        <td className="n c-min">{l.from_stock ? fmt(l.from_stock) : "–"}</td>
                        <td className="n c-un">{l.from_incoming ? <>{fmt(l.from_incoming)}<small className={`plain ${l.late ? "due over" : ""}`}>{l.late ? "arrives after due, " : "by "}{dateShort(l.arrives)}</small></> : "–"}</td>
                        <td className="n">{l.to_request ? <b>{fmt(l.to_request)}</b> : <span className="chip ok">Covered</span>}</td>
                      </tr>
                    ) : (
                      <tr key={l.item.id}>
                        <td className="nm"><b><Link className="et" to={`/stock/${l.item.id}`}>{l.item.name}</Link></b><small>{l.item.code}</small>{l.instead_of && <small className="plain">Used instead of {l.instead_of}</small>}</td>
                        <td className="n"><b>{fmt(l.needed)}</b></td>
                        <td className="n mu c-min">{l.per_unit}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
              <div className="col s4">
                <section className="panel facts"><div className="ph"><h2>Order details</h2></div>
                  <dl>
                    <div><dt>Customer</dt><dd>{o.customer}</dd></div>
                    <div><dt>Product</dt><dd>{o.product.name}</dd></div>
                    <div><dt>Batch</dt><dd>{o.batch ? <Link className="code" to={`/batches/${o.batch.id}`}>{o.batch.batch_no}</Link> : "None"}</dd></div>
                    <div><dt>Requests</dt><dd>{o.requests.length ? o.requests.map((r) => (
                      <span key={r.id}><Link className="code" to={`/purchasing/${r.id}`}>{r.number}</Link>{" "}</span>)) : "None"}</dd></div>
                  </dl></section>
              </div>
            </div>
            {sending && <DispatchModal order={o} onClose={() => setSending(false)} />}
            {confirming && <DeliveryModal order={o} lot={confirming} onClose={() => setConfirming(null)} />}
          </>
        );
      }}
    </Async>
  );
}
