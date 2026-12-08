import { createContext, useContext, useEffect } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAuth } from "../auth";
import { seesBuying } from "../lib/access";

/* One fixed path for each page, from where it sits in the menu. It never depends on how the
 * person got there. */

const STOCK = ["Stock", "/stock"];
const BUYING = ["Buying", "/purchasing"];
const FORECAST = ["Stock forecast", "/stock-forecast"];

const PAGES = {
  orders: [["Orders", "/orders"]],
  "market-risks": [["Market risks", "/market-risks"]],
  automation: [["Automatic preparation", "/automation"]],
  shortfalls: [BUYING, ["Shortfalls", "/shortfalls"]],
  purchasing: [BUYING, ["Requisitions", "/purchasing"]],
  approvals: [BUYING, ["Approvals", "/approvals"]],
  receiving: [BUYING, ["Receiving", "/receiving"]],
  budgets: [BUYING, ["Budgets", "/budgets"]],
  inbox: [BUYING, ["Vendor inbox", "/inbox"]],
  alternatives: [BUYING, ["Alternatives", "/alternatives"]],
  new: [BUYING, ["New request", "/new"]],
  batches: [["Production", "/batches"]],
  stock: [STOCK, ["Parts", "/stock"]],
  "common-parts": [["Common parts", "/common-parts"]],
  "finished-goods": [STOCK, ["Finished goods", "/finished-goods"]],
  bom: [STOCK, ["Bill of materials", "/bom"]],
  "stock-forecast": [FORECAST, ["Stock outlook", "/stock-forecast"]],
  "demand-forecast": [FORECAST, ["Expected demand", "/demand-forecast"]],
  forecast: [FORECAST, ["Forecast", "/forecast"]],
  suppliers: [["Suppliers", "/suppliers"]],
};

/** Home, the menu entry, the page, and for one record its own name. */
export function trail(pathname, leaf, buys = true) {
  const [, first, record] = pathname.split("/");
  let steps = PAGES[first];
  if (!buys && first === "receiving") steps = [["Receiving", "/receiving"]];
  if (!buys && first === "alternatives") steps = [["Alternatives", "/alternatives"]];
  if (!buys && first === "purchasing") steps = [];
  if (!steps) return [];
  const out = [["Home", "/"], ...steps];
  if (record) out.push([leaf || "…", pathname]);
  return out;
}

export const LeafContext = createContext(() => {});

/** A page showing one record says what it is called. */
export function CrumbLeaf({ label }) {
  const set = useContext(LeafContext);
  const { pathname } = useLocation();
  useEffect(() => { set({ pathname, label }); }, [set, pathname, label]);
  return null;
}

export default function Crumbs({ leaf }) {
  const { pathname } = useLocation();
  const { user } = useAuth();
  const steps = trail(pathname, leaf?.pathname === pathname ? leaf.label : null, seesBuying(user.role));
  if (!steps.length) return null;
  return (
    <nav className="crumbs" aria-label="Breadcrumb">
      <ol>
        {steps.map(([label, to], i) => (
          <li key={`${to}-${label}`}>
            {i === steps.length - 1 ? <span aria-current="page">{label}</span> : <Link to={to}>{label}</Link>}
          </li>))}
      </ol>
    </nav>
  );
}
