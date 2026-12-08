import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Async, Chip, Empty, Seg } from "./ui";
import { useApi } from "../hooks";
import { fmt } from "../lib/format";
import { divisionShort, kindLabel, stockChip } from "../lib/status";

const DAYS = 30;

/** Parts ranked by units issued in the last 30 days, with a tab for each division. */
export default function MostUsed({ divisions }) {
  const navigate = useNavigate();
  const [division, setDivision] = useState("");
  const state = useApi("/api/stock/most-used", { division, days: DAYS, limit: 20 });
  const counts = state.data?.by_division;
  const all = counts ? Object.values(counts).reduce((a, b) => a + b, 0) : undefined;
  const top = state.data?.items[0]?.issued || 1;

  return (
    <section className="panel">
      <div className="ph"><h2>Most used parts</h2><span className="mu">Units issued in the last {DAYS} days</span></div>
      <Seg label="Division" value={division} onChange={setDivision}
           options={[["", "All", all], ...divisions.map((d) => [d, divisionShort(d), counts?.[d]])]} />
      <Async state={state}>
        {(data) => data.items.length === 0 ? <Empty>No parts were issued</Empty> : (
          <ol className="ulist">
            {data.items.map((row, i) => (
              <li key={row.id}>
                <button type="button" className="ur" onClick={() => navigate(`/stock/${row.id}`)}>
                  <span className="rk num">{i + 1}.</span>
                  <span className="an"><b>{row.name}</b>
                    <small className="plain">{row.code} · {divisionShort(row.division)} · {kindLabel(row.kind)}</small></span>
                  <span className="ubar" aria-hidden="true"><i style={{ width: `${(row.issued / top) * 100}%` }} /></span>
                  <span className="pill num">Issued {fmt(row.issued)}</span>
                  <span className="uh num">{fmt(row.on_hand)}<small>on hand</small></span>
                  <Chip {...stockChip(row.status)} />
                </button>
              </li>
            ))}
          </ol>
        )}
      </Async>
    </section>
  );
}
