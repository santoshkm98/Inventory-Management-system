import { useApi } from "../hooks";
import { fmt, monthLabel } from "../lib/format";
import { gaugeTicks, gaugeTone, heatStep } from "../lib/visuals";
import { Async } from "./ui";

/** A half-circle of ticks, filled to a percentage. The colour follows stock state. */
export function Gauge({ pct }) {
  const { filled, total } = gaugeTicks(pct);
  const tone = gaugeTone(pct);
  const cx = 66;
  const cy = 66;
  const ticks = Array.from({ length: total }, (_, i) => {
    const angle = Math.PI - (i / (total - 1)) * Math.PI;
    const x = (r) => (cx + Math.cos(angle) * r).toFixed(1);
    const y = (r) => (cy - Math.sin(angle) * r).toFixed(1);
    return <line key={i} className={`t ${i < filled ? "on" : ""}`} x1={x(46)} y1={y(46)} x2={x(60)} y2={y(60)} />;
  });
  return (
    <div className={`gauge ${tone}`} role="img"
         aria-label={pct === null ? "No coverage figure" : `${pct}% coverage`}>
      <svg viewBox="0 0 132 72">{ticks}</svg>
      <b className="gv num">{pct === null ? "–" : `${pct}%`}</b>
    </div>
  );
}

const compact = (n) => (n >= 100000 ? `${(n / 100000).toFixed(1)}L` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n));

/** Units required per division and month, shaded by size. Clicking a row picks that division. */
export function Heatmap({ division, onPick }) {
  const state = useApi("/api/forecast/summary");
  return (
    <Async state={state}>
      {(data) => {
        if (!data.months.length) return null;
        const cells = data.rows.flatMap((r) => Object.values(r.months));
        const highest = Math.max(...cells);
        const { minimum, average, maximum } = data.stats;
        return (
          <section className="panel mb">
            <div className="ph"><h2>Requirement by division</h2>
              <div className="lg"><span>Units required each month</span></div></div>
            <div className="hm-stats">
              <div><b className="num">{fmt(minimum.units)}</b><span>Lowest month · {monthLabel(minimum.month)}</span></div>
              <div><b className="num">{fmt(average)}</b><span>Average month</span></div>
              <div><b className="num">{fmt(maximum.units)}</b><span>Highest month · {monthLabel(maximum.month)}</span></div>
            </div>
            <div className="hm" style={{ "--cols": data.months.length }}>
              <span />
              {data.months.map((m) => (
                <span key={m} className={`hm-m ${data.window.includes(m) ? "inwin" : ""}`}>{monthLabel(m)}</span>))}
              {data.rows.map((row) => (
                <HeatRow key={row.division} row={row} months={data.months} highest={highest}
                         active={division === row.division} onPick={onPick} />))}
            </div>
            <div className="hm-leg">
              <span>Required</span>
              {[["h0", "None"], ["h1", `Up to ${compact(Math.round(highest / 3))}`],
                ["h2", `Up to ${compact(Math.round((highest * 2) / 3))}`],
                ["h3", `Up to ${compact(highest)}`]].map(([cls, label]) => (
                <span key={cls}><i className={`hmc ${cls}`} />{label}</span>))}
            </div>
          </section>
        );
      }}
    </Async>
  );
}

function HeatRow({ row, months, highest, active, onPick }) {
  return (
    <>
      <button type="button" className={`hm-r ${active ? "on" : ""}`} aria-pressed={active}
              onClick={() => onPick(active ? "" : row.division)}>{row.division}</button>
      {months.map((m) => (
        <span key={m} className={`hmc h${heatStep(row.months[m], highest)}`}
              title={`${row.division} · ${monthLabel(m)}: ${fmt(row.months[m])} units`}>
          {row.months[m] ? compact(row.months[m]) : ""}</span>
      ))}
    </>
  );
}
