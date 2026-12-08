import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Async, Chip, Empty, Pager } from "../components/ui";
import { useApi, useDebounced } from "../hooks";
import { dateShort, fmt } from "../lib/format";
import { commonChip, divisionShort } from "../lib/status";

const PAGE_SIZE = 12;

function Stat({ label, value, tone }) {
  return (
    <div className={`kpi ${tone}`}>
      <span className="kl"><i />{label}</span>
      <span className="kv">{fmt(value)}</span>
    </div>
  );
}

export default function CommonParts() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const pair = params.getAll("division");
  const page = Number(params.get("page") || 1);
  const [text, setText] = useState(params.get("q") || "");
  const q = useDebounced(text.trim(), 250);
  const filters = useApi("/api/stock/filters");
  const divisions = filters.data?.divisions || [];

  const change = (next) => {
    const merged = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      merged.delete(key);
      for (const v of [].concat(value ?? [])) if (v !== "") merged.append(key, v);
    }
    setParams(merged, { replace: true });
  };

  useEffect(() => {
    if ((params.get("q") || "") !== q) change({ q, page: "" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  const list = useApi("/api/common-parts", {
    q: params.get("q") || "", division: pair, page, page_size: PAGE_SIZE,
  });

  // every pair of divisions, for the dropdown
  const pairs = divisions.flatMap((a, i) => divisions.slice(i + 1).map((b) => [a, b]));
  const chosen = pair.length === 2 ? pair.join("|") : "";

  return (
    <>
      <div className="kpis three">
        <Stat tone="k-req" label="Common parts" value={list.data?.counts.all ?? 0} />
        <Stat tone="k-out" label="Shortage" value={list.data?.counts.shortage ?? 0} />
        <Stat tone="k-ok" label="Covered" value={list.data?.counts.sufficient ?? 0} />
      </div>
      <div className="toolbar">
        <label className="sr" htmlFor="fq">Search</label>
        <input id="fq" type="text" className="tsearch" placeholder="Search part or code"
               value={text} onChange={(e) => setText(e.target.value)} />
        <label className="sr" htmlFor="fpair">Divisions</label>
        <select id="fpair" value={chosen}
                onChange={(e) => change({ division: e.target.value ? e.target.value.split("|") : [], page: "" })}>
          <option value="">All division pairs</option>
          {pairs.map(([a, b]) => (
            <option key={`${a}|${b}`} value={`${a}|${b}`}>{divisionShort(a)} + {divisionShort(b)}</option>))}
        </select>
        <span className="sp">{list.data ? `${list.data.total} parts` : ""}</span>
      </div>
      <section className="panel flush">
        <Async state={list}>
          {(data) => (
            <>
              <table className="dense">
                <thead>
                  <tr>
                    <th>Part</th>
                    <th className="c-sup">Vendor</th>
                    {divisions.map((d) => <th key={d} className="n c-dv">{divisionShort(d)}</th>)}
                    <th className="n c-cover">Needed{data.items.length ? ` by ${dateShort(data.items[0].until)}` : ""}</th>
                    <th className="n c-min">On hand</th>
                    <th className="n c-min">Requested</th>
                    <th className="n c-min">Ordered</th>
                    <th className="n">Short</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((row) => {
                    const need = Object.fromEntries(row.divisions.map((d) => [d.division, d.window]));
                    return (
                      <tr key={row.id} className="r" tabIndex={0} onClick={() => navigate(`/stock/${row.id}`)}
                          onKeyDown={(e) => { if (e.key === "Enter") navigate(`/stock/${row.id}`); }}>
                        <td className="nm"><b>{row.name}</b><small>{row.code}</small></td>
                        <td className="c-sup mu">{row.supplier.name}</td>
                        {divisions.map((d) => (
                          <td key={d} className="n c-dv">{d in need ? fmt(need[d]) : <span className="mu">–</span>}</td>))}
                        <td className="n c-cover"><b>{fmt(row.window_total)}</b></td>
                        <td className="n c-min">{fmt(row.on_hand)}</td>
                        <td className="n mu c-min">{row.requested ? fmt(row.requested) : "–"}</td>
                        <td className="n mu c-min">{row.ordered ? fmt(row.ordered) : "–"}</td>
                        <td className={`n ${row.short ? "due over" : "mu"}`}>{row.short ? fmt(row.short) : "–"}</td>
                        <td><Chip {...commonChip(row.status)} /></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {data.items.length === 0 && <Empty>No common parts</Empty>}
              <Pager total={data.total} size={PAGE_SIZE} page={page} onPage={(p) => change({ page: p === 1 ? "" : p })} />
            </>
          )}
        </Async>
      </section>
    </>
  );
}
