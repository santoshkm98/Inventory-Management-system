import { dateShort, fmt } from "../lib/format";

function Fig({ v, label, tone = "" }) {
  return <div className={`cf ${tone}`}><b className="num">{fmt(v)}</b><span>{label}</span></div>;
}

const Op = ({ s }) => <i className="cop" aria-hidden="true">{s}</i>;

/** How a quantity is made up, shown the same way everywhere:
 * needed - on hand - requested - ordered = short, then short + minimum top-up = to buy.
 * `p` is a position from the server; `buy` the quantity after the vendor's minimum order. */
export default function Breakdown({ p, buy = 0, make = false, title }) {
  const until = dateShort(p.until);
  const verb = make ? "To make" : "To buy";
  return (
    <div className="calc">
      {title && <small className="lab">{title}</small>}
      <div className="calc-row">
        <Fig v={p.needed} label={`Needed by ${until}`} /><Op s="−" />
        <Fig v={p.on_hand} label="On hand" /><Op s="−" />
        <Fig v={p.requested} label="Requested, no PO yet" /><Op s="−" />
        <Fig v={p.ordered} label="Ordered, not arrived" /><Op s="=" />
        <Fig v={p.short} tone={p.short ? "bad" : ""} label={p.short || !p.spare ? "Short" : `Short · ${fmt(p.spare)} spare`} />
      </div>
      {buy > 0 && (
        <div className="calc-row">
          <Fig v={p.short} label="Short" /><Op s="+" />
          <Fig v={p.top_up} label={`To keep the minimum of ${fmt(p.min_level)}`} /><Op s="=" />
          <Fig v={p.buy} label={buy > p.buy ? "Required" : verb} tone={buy > p.buy ? "" : "key"} />
          {buy > p.buy && (<><Op s="→" /><Fig v={buy} label={`${verb}, vendor minimum`} tone="key" /></>)}
        </div>)}
      {p.needed_later > 0 && <p className="mu calc-note">{fmt(p.needed_later)} more is needed after {until} and is not counted here.</p>}
    </div>
  );
}
