import { NavLink } from "react-router-dom";
import { useAuth } from "../auth";

// One menu entry, several related pages. Each tab: address, label, and the permission it needs.
const GROUPS = {
  buying: [
    ["/shortfalls", "1. Shortfalls", null],
    ["/purchasing", "2. Requisitions", null],
    ["/approvals", "3. Approvals", "view_prices"],
    ["/receiving", "4. Receiving", "view_prices"],
    ["/inbox", "Vendor inbox", "view_prices"],
    ["/alternatives", "Alternatives", "view_prices"],
    ["/budgets", "Budgets", "view_prices"],
  ],
  stock: [
    ["/stock", "Parts", null],
    ["/finished-goods", "Finished goods", null],
  ],
  forecast: [
    ["/stock-forecast", "Stock outlook", null],
    ["/demand-forecast", "Expected demand", null],
  ],
};

/** The group a page belongs to, from the first part of its address. */
export const groupOf = (segment) => Object.keys(GROUPS).find((g) => GROUPS[g].some(([to]) => to === `/${segment}`));

export default function PageTabs({ group }) {
  const { can } = useAuth();
  return (
    <nav className="btabs" aria-label="Section">
      {GROUPS[group].filter(([, , action]) => !action || can(action)).map(([to, label]) => (
        <NavLink key={to} to={to} end>{label}</NavLink>))}
    </nav>
  );
}
