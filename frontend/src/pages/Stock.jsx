import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import MostUsed from "../components/MostUsed";
import { Async, Chip, Empty, LevelMeter, Pager, Seg } from "../components/ui";
import { useApi, useDebounced } from "../hooks";
import { coverClass, coverText, dateShort, daysText, fmt, urgency } from "../lib/format";
import { divisionShort, kindLabel, stockChip } from "../lib/status";

const PAGE_SIZE = 12;

function Th({ id, label, cls = "", sort, dir, onSort }) {
  const on = sort === id;
  return (
    <th className={cls} aria-sort={on ? (dir === "asc" ? "ascending" : "descending") : "none"}>
      <button type="button" onClick={() => onSort(id)}>
        {label}<span className="ar">{on ? (dir === "asc" ? "↑" : "↓") : ""}</span></button>
    </th>
  );
}

export default function Stock() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") || "all";
  const division = params.get("division") || "";
  const kind = params.get("kind") || "";
  const view = params.get("view") || "all";
  const supplier = params.get("supplier_id") || "";
  const sort = params.get("sort") || "severity";
  const dir = params.get("dir") || "asc";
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
  const list = useApi("/api/stock", {
    q: params.get("q") || "", division, kind, supplier_id: supplier,
    status: status === "all" ? "" : status, sort, dir, page, page_size: PAGE_SIZE,
  });

  const onSort = (id) => change(sort === id
    ? { dir: dir === "asc" ? "desc" : "asc", page: "" } : { sort: id, dir: "asc", page: "" });
  const sortProps = { sort, dir, onSort };
  const counts = list.data?.counts;

  const views = (
    <Seg label="View" value={view} onChange={(v) => change({ view: v === "all" ? "" : v, page: "" })}
         options={[["all", "All parts"], ["used", "Most used"]]} />
  );
  if (view === "used") {
    return (
      <>
        <div className="toolbar">{views}</div>
        <MostUsed divisions={filters.data?.divisions || []} />
      </>
    );
  }

  return (
    <>
      <div className="toolbar one">
        {views}
        <label className="sr" htmlFor="fst">Status</label>
        <select id="fst" value={status}
                onChange={(e) => change({ status: e.target.value === "all" ? "" : e.target.value, page: "" })}>
          {[["all", "All status"], ["out", "Out"], ["low", "Low"], ["ok", "OK"]].map(([k, l]) => (
            <option key={k} value={k}>{counts && k !== "all" ? `${l} (${counts[k]})` : l}</option>))}
        </select>
        <label className="sr" htmlFor="fq">Search</label>
        <input id="fq" type="text" className="tsearch" placeholder="Search"
               value={text} onChange={(e) => setText(e.target.value)} />
        <label className="sr" htmlFor="fdiv">Division</label>
        <select id="fdiv" value={division} onChange={(e) => change({ division: e.target.value, page: "" })}>
          <option value="">All divisions</option>
          {filters.data?.divisions.map((d) => <option key={d} value={d}>{d}</option>)}
        </select>
        <label className="sr" htmlFor="fkind">Type</label>
        <select id="fkind" value={kind} onChange={(e) => change({ kind: e.target.value, page: "" })}>
          <option value="">All types</option>
          {filters.data?.kinds.map((k) => <option key={k} value={k}>{kindLabel(k)}</option>)}
        </select>
        <label className="sr" htmlFor="fsup">Vendor</label>
        <select id="fsup" value={supplier} onChange={(e) => change({ supplier_id: e.target.value, page: "" })}>
          <option value="">All vendors</option>
          {filters.data?.suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <span className="sp">{list.data ? `${list.data.total} items` : ""}</span>
      </div>
      <section className="panel flush">
        <Async state={list}>
          {(data) => (
            <>
              <table className="dense">
                <thead>
                  <tr>
                    <Th id="name" label="Part" {...sortProps} />
                    <th className="c-type">Type</th>
                    <th className="c-sup">Vendor</th>
                    <Th id="severity" label="On hand vs min" cls="c-lvl" {...sortProps} />
                    <Th id="on_hand" label="On hand" cls="n" {...sortProps} />
                    <Th id="needed" label={data.items.length ? `Needed by ${dateShort(data.items[0].needed_until)}` : "Needed"} cls="n c-nd" {...sortProps} />
                    <Th id="min_level" label="Min" cls="n c-min" {...sortProps} />
                    <Th id="cover" label="Cover" cls="n c-cover" {...sortProps} />
                    <Th id="days_left" label="Days left" cls="n c-days" {...sortProps} />
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((item) => (
                    <tr key={item.id} className="r" tabIndex={0}
                        onClick={() => navigate(`/stock/${item.id}`)}
                        onKeyDown={(e) => { if (e.key === "Enter") navigate(`/stock/${item.id}`); }}>
                      <td className="nm"><b>{item.name}</b><small>{item.code} · {divisionShort(item.division)}</small></td>
                      <td className="c-type mu">{kindLabel(item.kind)}</td>
                      <td className="c-sup mu">{item.supplier.name}</td>
                      <td className="c-lvl"><LevelMeter status={item.status} onHand={item.on_hand} min={item.min_level} /></td>
                      <td className="n"><b>{fmt(item.on_hand)}</b></td>
                      <td className="n c-nd">{item.needed ? fmt(item.needed) : <span className="mu">–</span>}</td>
                      <td className="n mu c-min">{fmt(item.min_level)}</td>
                      <td className={`n dcl c-cover ${coverClass(item.cover_months)}`}>
                        {coverText(item.cover_months)}</td>
                      <td className={`n dcl c-days ${item.on_hand === 0 ? "u1" : urgency(item.days_left)}`}>
                        {item.on_hand === 0 ? "0" : daysText(item.days_left)}</td>
                      <td><Chip {...stockChip(item.status)} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data.items.length === 0 && <Empty>No items match</Empty>}
              <Pager total={data.total} size={PAGE_SIZE} page={page} onPage={(p) => change({ page: p === 1 ? "" : p })} />
            </>
          )}
        </Async>
      </section>
    </>
  );
}
