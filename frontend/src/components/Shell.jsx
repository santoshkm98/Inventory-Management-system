import { useEffect, useState } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../auth";
import { Icon } from "../icons";
import { useApi, useMedia } from "../hooks";
import { dateTime } from "../lib/format";
import { useApp } from "../state";
import AskPanel from "./AskPanel";
import Crumbs, { LeafContext } from "./Crumbs";
import PageTabs, { groupOf } from "./PageTabs";
import { seesBuying } from "../lib/access";
import ToDo from "./ToDo";
import Notifications from "./Notifications";
import Palette from "./Palette";

const ROLE_LABEL = {
  store_manager: "Store Manager", procurement: "Procurement", production: "Production",
  admin: "Admin", purchase_manager: "Purchase Manager", viewer: "Viewer",
  engineer: "Engineer", quality: "Quality",
};

const TITLES = {
  "": "Dashboard", budgets: "Buying", "finished-goods": "Stock", stock: "Stock", "common-parts": "Common parts", forecast: "Forecast",
  bom: "Bill of materials", automation: "Automatic preparation", "market-risks": "Market risks",
  "stock-forecast": "Stock forecast", orders: "Orders",
  new: "New request", approvals: "Buying",
  "demand-forecast": "Stock forecast",
  purchasing: "Buying", shortfalls: "Buying", inbox: "Buying", receiving: "Buying",
  suppliers: "Supplier performance",
  batches: "Batches",
};
const NAV_OF = { "": "dash", orders: "orders", batches: "batches", suppliers: "suppliers",
                 stock: "stock", "common-parts": "common", "finished-goods": "stock", bom: "stock",
                 "stock-forecast": "forecast", "demand-forecast": "forecast", forecast: "forecast",
                 shortfalls: "buying", purchasing: "buying", approvals: "buying", receiving: "buying",
                 alternatives: "buying", budgets: "buying", inbox: "buying", new: "buying", automation: "none", "market-risks": "market" };

// One short list, in the order the work flows. Related pages share an entry and sit in tabs.
const NAV = [
  ["dash", "/", "Dashboard", "dash"],
  ["orders", "/orders", "Orders", "order"],
  ["buying", "/purchasing", "Buying", "req"],
  ["receiving", "/receiving", "Receiving", "recv"],
  ["batches", "/batches", "Production", "batch"],
  ["alternatives", "/alternatives", "Alternatives", "refresh"],
  ["stock", "/stock", "Stock", "stock"],
  ["common", "/common-parts", "Common parts", "common"],
  ["forecast", "/stock-forecast", "Stock forecast", "forecast"],
  ["suppliers", "/suppliers", "Suppliers", "supplier"],
  ["market", "/market-risks", "Market risks", "alert"],
];

// Menu entries only some roles may see. The server checks the same rule again.
const GATE = { suppliers: "view_suppliers", market: "view_market" };

const initials = (name) => name.split(" ").map((w) => w[0]).join("");

function read(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}

function useBadges() {
  const notes = useApi("/api/notifications", { page_size: 1 });
  const work = useApi("/api/my-work");
  return {
    unread: notes.data?.unread ?? 0,
    work: work.data,
    // the admin has no tasks of their own; the number is what is waiting across the plant
    todo: work.data ? (work.data.plant.length ? 0 : work.data.todo.length) : 0,
  };
}

export default function Shell() {
  const { user, signOut, can } = useAuth();
  const { theme, toggleTheme, version } = useApp();
  const { pathname } = useLocation();
  const first = pathname.split("/")[1] || "";
  const [leaf, setLeaf] = useState(null);
  const buys = seesBuying(user.role);
  const title = !buys && first === "receiving" ? "Receiving"
    : !buys && first === "alternatives" ? "Alternatives"
    : !buys && first === "purchasing" ? "Requisition" : TITLES[first] || "Stores";
  const group = groupOf(first);
  // people outside buying get the one page they need, without the buying tabs
  const tabs = group && pathname.split("/").length === 2 && (group !== "buying" || buys) ? group : null;
  const badges = useBadges();
  const wide = useMedia("(min-width: 1360px)");
  const mobile = useMedia("(max-width: 760px)");
  const [saved, setSaved] = useState(() => read("stores-nav"));
  const nav = mobile ? "full" : saved || (wide ? "full" : "rail");
  const [drawer, setDrawer] = useState(false);
  const [palette, setPalette] = useState(false);
  const [todo, setTodo] = useState(false);
  const [popover, setPopover] = useState(null);
  const [updated, setUpdated] = useState(() => new Date());

  useEffect(() => { setUpdated(new Date()); }, [version]);
  useEffect(() => { setDrawer(false); setPopover(null); setTodo(false); }, [pathname]);
  useEffect(() => { document.title = `${title} · Stores`; }, [title]);

  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((open) => !open);
      } else if (e.key === "/" && !/INPUT|SELECT|TEXTAREA/.test(e.target.tagName)) {
        e.preventDefault();
        setPalette(true);
      } else if (e.key === "Escape") {
        setPopover(null);
        setDrawer(false);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const togglePopover = (which) => (event) => {
    const rect = event.currentTarget.getBoundingClientRect();
    setPopover((open) => (open?.which === which ? null : { which, rect }));
  };

  const collapse = () => {
    const next = nav === "rail" ? "full" : "rail";
    setSaved(next);
    try { localStorage.setItem("stores-nav", next); } catch { /* ignore */ }
  };

  const popStyle = popover && (() => {
    const width = Math.min(380, window.innerWidth - 24);
    return { left: Math.max(12, Math.min(popover.rect.right - width, window.innerWidth - width - 12)),
             top: popover.rect.bottom + 8 };
  })();

  const active = user.role === "store_manager" && first === "receiving" ? "receiving"
    : first === "alternatives" && !buys ? "alternatives" : NAV_OF[first] || "dash";
  const mac = /Mac|iPhone|iPad/.test(navigator.platform);

  return (
    <div className="app" data-nav={nav} data-drawer={drawer ? "open" : "closed"}
         onClick={(e) => { if (popover && !e.target.closest(".pop, .ib")) setPopover(null); }}>
      <div className="scrim" onClick={() => setDrawer(false)} />
      <aside className="side" aria-label="Main">
        <Link className="brand" to="/"><i>S</i><span className="lab">Stores</span></Link>
        <div className="nlist">
          {NAV.filter(([key]) => (key === "buying" ? seesBuying(user.role)
            : key === "receiving" ? user.role === "store_manager"
            : key === "alternatives" ? ["engineer", "quality", "production", "store_manager"].includes(user.role)
              : !GATE[key] || can(GATE[key]))).map(([key, to, label, icon]) => (
            <Link key={key} className="nv" to={to} data-label={label}
                  aria-current={active === key ? "page" : undefined}
                  data-tip={nav === "rail" && !mobile ? label : undefined}>
              <Icon name={icon} /><span className="lab">{label}</span>
            </Link>
          ))}
        </div>
        <div className="sbot">
          <button type="button" className="nv collapse" onClick={collapse}
                  data-tip={nav === "rail" ? "Expand menu" : undefined}>
            <Icon name="panel" /><span className="lab">Collapse</span></button>
          <div className="user">
            <div className="av">{initials(user.name)}</div>
            <div><b>{user.name}</b><small>{ROLE_LABEL[user.role]}</small></div>
          </div>
        </div>
      </aside>

      <div className="main">
        <header className="top">
          <button type="button" className="ib menu" aria-label="Open menu"
                  onClick={() => setDrawer(true)}><Icon name="menu" /></button>
          <h1>{title}</h1>
          <span className="upd">Updated {dateTime(updated).split(", ")[1]}</span>
          <button type="button" className="sbtn" aria-label="Search items and requests"
                  onClick={() => setPalette(true)}>
            <Icon name="search" /><span>Search items, requests</span>
            <kbd className="kbd">{mac ? "⌘ K" : "Ctrl K"}</kbd></button>
          {can("raise_request") && (
            <Link className="btn p" to="/new"><Icon name="plus" /><span className="ptxt">New request</span></Link>
          )}
          <button type="button" className="btn todo-btn" aria-label={`To do, ${badges.todo} waiting for you`}
                  onClick={() => setTodo(true)}>
            <Icon name="tick" /><span className="ptxt">To do</span>
            {badges.todo > 0 && <span className="todo-n">{badges.todo}</span>}</button>
          <button type="button" className="ib themeb" onClick={toggleTheme}
                  aria-label={theme === "dark" ? "Light theme" : "Dark theme"}>
            <Icon name={theme === "dark" ? "sun" : "moon"} /></button>
          <button type="button" className="ib" id="bell" aria-label="Notifications"
                  onClick={togglePopover("bell")}>
            <Icon name="bell" />{badges.unread > 0 && <span className="badge">{badges.unread}</span>}</button>
          <button type="button" className="ib" aria-label="Account" onClick={togglePopover("user")}>
            <span className="av" style={{ width: 32, height: 32, background: "var(--accent)",
                                           color: "var(--on-accent)" }}>{initials(user.name)}</span></button>
        </header>
        <main className="view"><Crumbs leaf={leaf} />{tabs && <PageTabs group={tabs} />}
          <LeafContext.Provider value={setLeaf}><Outlet /></LeafContext.Provider></main>
      </div>

      {popover && (
        <div className="pop" style={popStyle}>
          {popover.which === "bell" ? <Notifications onClose={() => setPopover(null)} /> : (
            <>
              <div className="pmi" style={{ borderTop: 0, height: 56 }}>
                <span className="av" style={{ background: "var(--accent)", color: "var(--on-accent)" }}>
                  {initials(user.name)}</span>
                <span><b>{user.name}</b><small style={{ display: "block" }}>{ROLE_LABEL[user.role]}</small></span>
              </div>
              {can("manage_automation") && (
                <Link className="pmi" to="/automation" onClick={() => setPopover(null)}>
                  <Icon name="refresh" size={16} /> Automatic preparation</Link>)}
              <button type="button" className="pmi" onClick={toggleTheme}>
                <Icon name={theme === "dark" ? "sun" : "moon"} size={16} /> {theme === "dark" ? "Light theme" : "Dark theme"}</button>
              <button type="button" className="pmi" onClick={signOut}>
                <Icon name="logout" size={16} /> Sign out</button>
            </>
          )}
        </div>
      )}
      {palette && <Palette onClose={() => setPalette(false)} />}
      {todo && <ToDo data={badges.work} onClose={() => setTodo(false)} />}
      <AskPanel />
    </div>
  );
}
