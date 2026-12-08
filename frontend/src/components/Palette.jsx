import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import { seesBuying, seesReceiving } from "../lib/access";
import { Icon } from "../icons";
import { useApi, useDebounced } from "../hooks";
import { daysText } from "../lib/format";

const PAGES = [
  ["Finished goods", "/finished-goods", "batch"], ["Budgets", "/budgets", "req"], ["Dashboard", "/", "dash"], ["Stock", "/stock", "stock"],
  ["Common parts", "/common-parts", "common"], ["Stock forecast", "/stock-forecast", "forecast"],
  ["Orders received", "/orders", "order"], ["Purchasing", "/purchasing", "req"], ["Shortfalls", "/shortfalls", "forecast"], ["Expected demand", "/demand-forecast", "forecast"], ["Approvals", "/approvals", "tick"], ["Receiving", "/receiving", "recv"], ["Supplier performance", "/suppliers", "order"],
  ["New request", "/new", "plus"], ["Batches", "/batches", "batch"],
  ["Market risks", "/market-risks", "alert"],
];

const itemSub = (item) => `${item.code} · ${item.on_hand ? "" : "out of stock"}${
  item.days_left !== null && item.days_left !== undefined ? `${daysText(item.days_left)} days left` : ""}`
  .replace(/ · $/, "");

export default function Palette({ onClose }) {
  const navigate = useNavigate();
  const { user } = useAuth();
  const buyingPages = ["/purchasing", "/shortfalls", "/approvals", "/budgets"];
  const pages = PAGES.filter(([, to]) => (buyingPages.includes(to) ? seesBuying(user.role)
    : to === "/receiving" ? seesReceiving(user.role)
      : to === "/market-risks" ? ["admin", "purchase_manager", "procurement", "store_manager"].includes(user.role) : true));
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const input = useRef(null);
  const q = useDebounced(query.trim(), 200);
  const items = useApi("/api/stock", q ? { q, page_size: 6 } : { status: "low", page_size: 4 });
  const requests = useApi("/api/requests", { page_size: 100 });
  const orders = useApi("/api/orders", { page_size: 100 });

  useEffect(() => { input.current?.focus(); }, []);

  const groups = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const out = [];
    const stockRows = (items.data?.items || []).map((i) => ({
      key: `i${i.id}`, dot: i.status, title: i.name, sub: itemSub(i), to: `/stock/${i.id}`,
    }));
    if (stockRows.length) out.push({ name: needle ? "Items" : "Needs attention", rows: stockRows });
    if (needle) {
      const reqRows = (requests.data?.items || [])
        .filter((r) => r.number.toLowerCase().includes(needle)).slice(0, 3)
        .map((r) => ({ key: `r${r.id}`, icon: "doc", title: r.number,
                       sub: `${r.lines_count} line${r.lines_count === 1 ? "" : "s"} · ${r.status}`,
                       to: `/purchasing/${r.id}` }));
      if (reqRows.length) out.push({ name: "Procurement requests", rows: reqRows });
      const orderRows = (orders.data?.items || [])
        .filter((o) => `${o.number} ${o.customer}`.toLowerCase().includes(needle)).slice(0, 3)
        .map((o) => ({ key: `o${o.id}`, icon: "order", title: o.number,
                       sub: `${o.customer} · ${o.status.replace("_", " ")}`, to: `/orders/${o.id}` }));
      if (orderRows.length) out.push({ name: "Orders", rows: orderRows });
    }
    const found = pages.filter(([label]) => !needle || label.toLowerCase().includes(needle))
      .map(([label, to, icon]) => ({ key: `p${to}`, icon, title: label, sub: "", to }));
    if (found.length) out.push({ name: "Go to", rows: found });
    return out;
  }, [query, items.data, requests.data, orders.data]);

  const flat = groups.flatMap((g) => g.rows);
  const active = Math.min(index, Math.max(0, flat.length - 1));

  const open = (row) => {
    if (!row) return;
    onClose();
    navigate(row.to);
  };

  const onKeyDown = (e) => {
    if (e.key === "Escape") { onClose(); return; }
    if (e.key === "ArrowDown") { e.preventDefault(); setIndex((active + 1) % Math.max(1, flat.length)); }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      setIndex((active - 1 + flat.length) % Math.max(1, flat.length));
    }
    if (e.key === "Enter") { e.preventDefault(); open(flat[active]); }
  };

  useEffect(() => {
    document.querySelector(".palr[aria-selected=true]")?.scrollIntoView({ block: "nearest" });
  }, [active]);

  let position = -1;
  return (
    <div className="pal" role="dialog" aria-label="Command palette" aria-modal="true"
         onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="palbox" onKeyDown={onKeyDown}>
        <div className="palin">
          <Icon name="search" />
          <input ref={input} type="text" placeholder="Search items, requests, pages"
                 autoComplete="off" aria-label="Search" value={query}
                 onChange={(e) => { setQuery(e.target.value); setIndex(0); }} />
          <kbd className="kbd">Esc</kbd>
        </div>
        <div className="pall" role="listbox">
          {groups.length === 0 && <div className="empty">No results</div>}
          {groups.map((group) => (
            <div key={group.name}>
              <div className="palh">{group.name}</div>
              {group.rows.map((row) => {
                position += 1;
                const mine = position;
                return (
                  <button key={row.key} type="button" className="palr" role="option"
                          aria-selected={mine === active} onClick={() => open(row)}
                          onMouseMove={() => setIndex(mine)}>
                    {row.dot ? <i className={`sdot ${row.dot}`} /> : <span className="mu"><Icon name={row.icon} /></span>}
                    <span><b>{row.title}</b>{row.sub && <small>{row.sub}</small>}</span>
                    <span className="kbd">{mine === active ? "Enter" : ""}</span>
                  </button>
                );
              })}
            </div>
          ))}
        </div>
        <div className="palf"><span>Up and down to move</span><span>Enter to open</span></div>
      </div>
    </div>
  );
}
