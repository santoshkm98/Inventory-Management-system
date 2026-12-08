import { useWidth } from "../hooks";
import { dateShort, fmt } from "../lib/format";
import { levelChart } from "../lib/chart";

const HEIGHT = 270;

/** 30 days of stock level with the minimum, receipts and a dashed run-out projection. */
export default function LevelChart({ item, receipts }) {
  const [ref, measured] = useWidth();
  const width = Math.max(280, measured);
  const chart = levelChart({
    history: item.level_history, min: item.min_level, onHand: item.on_hand,
    daysLeft: item.days_left, dailyUse: item.daily_use, width, height: HEIGHT,
  });
  const days = item.level_history;
  const last = days.length - 1;
  const receiptByDate = new Map(receipts.map((r) => [r.date, r]));
  const dots = days.map((d, i) => [d, i]).filter(([d]) => receiptByDate.has(d.date));
  const latest = dots.length ? dots[dots.length - 1] : null;
  const { x, y } = chart;

  return (
    <div ref={ref}>
      <svg className="lv" viewBox={`0 0 ${width} ${HEIGHT}`} width="100%" role="img"
           aria-label={`${item.name} stock level, last 30 days and projection`}>
        {chart.grid.map((g) => (
          <g key={g.label}>
            <line className="gl" x1={chart.left} x2={chart.right} y1={g.y} y2={g.y} />
            <text className="ax" x={chart.left - 6} y={g.y + 4} textAnchor="end">{g.label}</text>
          </g>
        ))}
        <rect className="zone" x={chart.left} y={chart.minY} width={chart.right - chart.left}
              height={chart.zoneHeight} />
        <rect className="fut" x={chart.todayX} y={chart.top} width={chart.right - chart.todayX}
              height={chart.zeroY - chart.top} />
        <line className="tl" x1={chart.todayX} x2={chart.todayX} y1={chart.top} y2={chart.zeroY} />
        <path className="area" d={chart.areaPath} />
        <line className="minl" x1={chart.left} x2={chart.right} y1={chart.minY} y2={chart.minY} />
        <text className="minx" x={chart.right} y={chart.minY - 6} textAnchor="end">{chart.minLabel}</text>
        <path className="ln" d={chart.path} />
        {chart.projection && (
          <>
            <line className="pj" x1={chart.todayX} y1={chart.projection.startY}
                  x2={chart.projection.x} y2={chart.projection.y} />
            <circle className={`pd ${chart.projection.hot ? "hot" : ""}`} cx={chart.projection.x}
                    cy={chart.projection.y} r="5" />
            {(() => {
              const room = chart.projection.x < chart.endX - 130;
              return (
                <text className="pl2" x={room ? chart.projection.x + 11 : chart.projection.x - 11}
                      y={room ? chart.projection.y - 9 : Math.max(chart.projection.y - 12, chart.top + 12)}
                      textAnchor={room ? "start" : "end"}>{chart.projection.label}</text>
              );
            })()}
          </>
        )}
        {dots.map(([d, i]) => (
          <circle key={d.date} className="rd" cx={x(i)} cy={y(d.on_hand)} r="5">
            <title>{`${dateShort(d.date)} · Receipt +${fmt(receiptByDate.get(d.date).qty)}`}</title>
          </circle>
        ))}
        {latest && (
          <text className="rl"
                x={Math.min(x(latest[1]) + 9, x(last) - 84)}
                y={Math.max(y(latest[0].on_hand) - 10, chart.top + 10)}>
            +{fmt(receiptByDate.get(latest[0].date).qty)} received</text>
        )}
        <text className="ax" x={x(0)} y={HEIGHT - 6} textAnchor="start">{dateShort(days[0].date)}</text>
        <text className="ax" x={x(15)} y={HEIGHT - 6} textAnchor="middle">{dateShort(days[15].date)}</text>
        <text className="ax tdy" x={x(last)} y={HEIGHT - 6} textAnchor="middle">Today</text>
        <text className="ax" x={chart.endX} y={HEIGHT - 6} textAnchor="end">+14 d</text>
        {days.map((d, i) => (
          <rect key={`h${d.date}`} className="hv" x={x(i) - chart.step / 2} y={chart.top}
                width={chart.step} height={chart.zeroY - chart.top}>
            <title>{`${dateShort(d.date)} · ${fmt(d.on_hand)} on hand`}</title>
          </rect>
        ))}
      </svg>
    </div>
  );
}
