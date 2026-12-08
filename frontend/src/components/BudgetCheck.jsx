import { rupees } from "../lib/format";

/** What an award does to each division's monthly budget. */
export default function BudgetCheck({ rows }) {
  if (!rows?.length) return null;
  return (
    <table className="dense bud">
      <thead><tr><th>Budget this month</th><th className="n c-min">Budget</th><th className="n c-min">Already committed</th>
        <th className="n">This award</th><th className="n">Left after</th></tr></thead>
      <tbody>
        {rows.map((b) => (
          <tr key={b.division}>
            <td className="nm"><b>{b.division}</b>{b.budget === null && <small className="plain">No budget set</small>}</td>
            <td className="n mu c-min">{b.budget === null ? "–" : rupees(b.budget)}</td>
            <td className="n mu c-min">{rupees(b.committed)}</td>
            <td className="n">{rupees(b.this_award)}</td>
            <td className={`n ${b.over ? "due over" : ""}`}>{b.left_after === null ? "–" : b.over ? `Over by ${rupees(-b.left_after)}` : rupees(b.left_after)}</td>
          </tr>))}
      </tbody>
    </table>
  );
}
