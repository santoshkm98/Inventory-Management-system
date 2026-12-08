import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Async, Chip, Empty, Pager, Seg } from "../components/ui";
import { useApi, useDebounced } from "../hooks";
import { coverClass, coverText, fmt, monthLabel } from "../lib/format";
import { divisionShort, forecastChip } from "../lib/status";
import { Heatmap } from "../components/Visuals";

const PAGE_SIZE = 12;

export default function Forecast() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") || "all";
  const division = params.get("division") || "";
  const supplier = params.get("supplier_id") || "";
  const page = Number(params.get("page") || 1);
  const [text, setText] = useState(params.get("q") || "");
  const q = useDebounced(text.trim(), 250);

  const change = (next) => {
    const merged = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      if (value === "" || value === null || value === undefined) merged.delete(key);
      else merged.set(key, value);
    }
    setParams(merged, { replace: true });
  };

  useEffect(() => {
    if ((params.get("q") || "") !== q) change({ q, page: "" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  const filters = useApi("/api/stock/filters");
  const list = useApi("/api/forecast", {
    q: params.get("q") || "", division, supplier_id: supplier,
    status: status === "all" ? "" : status, page, page_size: PAGE_SIZE,
  });
  const counts = list.data?.counts;

  return (
    <>
      <Heatmap division={division} onPick={(d) => change({ division: d, page: "" })} />
      <div className="toolbar">
        <Seg label="Status" value={status} onChange={(v) => change({ status: v === "all" ? "" : v, page: "" })}
             options={[["all", "All", counts?.all], ["shortage", "Shortage", counts?.shortage],
                       ["on_order", "On order", counts?.on_order], ["sufficient", "Sufficient", counts?.sufficient],
                       ["none", "No forecast", counts?.none]]} />
        <label className="sr" htmlFor="fq">Search</label>
        <input id="fq" type="text" className="tsearch" placeholder="Search part or code"
               value={text} onChange={(e) => setText(e.target.value)} />
        <label className="sr" htmlFor="fdiv">Division</label>
        <select id="fdiv" value={division} onChange={(e) => change({ division: e.target.value, page: "" })}>
          <option value="">All divisions</option>
          {filters.data?.divisions.map((d) => <option key={d} value={d}>{d}</option>)}
        </select>
        <label className="sr" htmlFor="fsup">Vendor</label>
        <select id="fsup" value={supplier} onChange={(e) => change({ supplier_id: e.target.value, page: "" })}>
          <option value="">All vendors</option>
          {filters.data?.suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <span className="sp">{list.data ? `${list.data.total} parts` : ""}</span>
      </div>
      <section className="panel flush">
        <Async state={list}>
          {(data) => (
            <>
              <table className="dense fc">
                <thead>
                  <tr>
                    <th>Part</th>
                    <th className="c-div">Division</th>
                    <th className="c-sup">Vendor</th>
                    <th className="n c-cover">In stock</th>
                    {data.months.map((m) => (
                      <th key={m} className={`n c-mo ${data.window.includes(m) ? "inwin" : ""}`}>{monthLabel(m)}</th>
                    ))}
                    <th className="n c-cover">Cover</th>
                    <th className="n">Short, 3 months</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((row) => (
                    <tr key={row.id} className="r" tabIndex={0} onClick={() => navigate(`/stock/${row.id}`)}
                        onKeyDown={(e) => { if (e.key === "Enter") navigate(`/stock/${row.id}`); }}>
                      <td className="nm"><b>{row.name}</b><small>{row.code}</small></td>
                      <td className="c-div mu">{divisionShort(row.division)}</td>
                      <td className="c-sup mu">{row.supplier.name}</td>
                      <td className="n c-cover"><b>{fmt(row.on_hand)}</b></td>
                      {data.months.map((m) => (
                        <td key={m} className={`n c-mo ${data.window.includes(m) ? "inwin" : "mu"}`}>
                          {row.requirements[m] ? fmt(row.requirements[m]) : "–"}</td>
                      ))}
                      <td className={`n dcl c-cover ${coverClass(row.cover_months)}`}>{coverText(row.cover_months)}</td>
                      <td className={`n ${row.to_procure ? "due over" : "mu"}`}>{row.to_procure ? fmt(row.to_procure) : "–"}</td>
                      <td><Chip {...forecastChip(row.status)} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data.items.length === 0 && <Empty>No parts match</Empty>}
              <Pager total={data.total} size={PAGE_SIZE} page={page} onPage={(p) => change({ page: p === 1 ? "" : p })} />
            </>
          )}
        </Async>
      </section>
    </>
  );
}
