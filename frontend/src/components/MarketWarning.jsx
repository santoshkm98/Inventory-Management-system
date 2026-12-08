import { Link } from "react-router-dom";
import { useAuth } from "../auth";
import { useApi } from "../hooks";
import { plural } from "../lib/format";
import { Chip } from "./ui";

/** One line on a part or requisition when an unreviewed market notice could touch it. */
export default function MarketWarning({ itemIds }) {
  const { can } = useAuth();
  const state = useApi("/api/market/warnings", undefined, can("view_market"));
  const rows = itemIds.flatMap((id) => state.data?.[id] || []);
  if (!rows.length) return null;
  const high = rows.some((r) => r.level === "high");
  return (
    <section className="panel mb">
      <Link className="orow" to="/market-risks">
        <span className="an"><b>{plural(rows.length, "market notice")} to review</b><small className="plain">{rows[0].publisher}: {rows[0].title}</small></span>
        <Chip cls={high ? "out" : "low"} label={high ? "High risk" : "Possible risk"} /></Link>
    </section>
  );
}
