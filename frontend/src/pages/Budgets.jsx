import { useState } from "react";
import { useAuth } from "../auth";
import { Async, Seg } from "../components/ui";
import { useApi } from "../hooks";
import { api, errorText } from "../lib/api";
import { dateShort, monthLabel, rupees } from "../lib/format";
import { useApp } from "../state";

const monthStart = (ahead) => {
  const now = new Date(Date.now() + 5.5 * 3600 * 1000);
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + ahead, 1)).toISOString().slice(0, 10);
};

function Row({ r, month, canSet }) {
  const { bump, toast } = useApp();
  const [value, setValue] = useState(r.budget === null ? "" : String(r.budget));
  const [busy, setBusy] = useState(false);
  const changed = value.trim() !== "" && Number(value) !== r.budget;
  const save = async () => {
    const amount = Number(value.replace(/,/g, ""));
    if (!(amount >= 0)) { toast("Enter an amount of zero or more"); return; }
    setBusy(true);
    try {
      await api.post("/api/purchasing/budgets", { division: r.division, month, amount });
      toast(`Budget saved for ${r.division}`);
      bump();
    } catch (e) {
      toast(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <tr>
      <td className="nm"><b>{r.division}</b>{r.set_by && <small className="plain">Set by {r.set_by} · {dateShort(r.set_at)}</small>}</td>
      <td className="n">{canSet ? (
        <span className="bud-in">
          <input type="text" inputMode="decimal" className="pq" aria-label={`Budget for ${r.division}`} value={value} onChange={(e) => setValue(e.target.value)} />
          <button type="button" className="btn s" disabled={busy || !changed} onClick={save}>Save</button>
        </span>) : r.budget === null ? "Not set" : rupees(r.budget)}</td>
      <td className="n">{rupees(r.committed)}</td>
      <td className="n mu c-min">{r.waiting ? rupees(r.waiting) : "–"}</td>
      <td className={`n ${r.left !== null && r.left < 0 ? "due over" : ""}`}><b>{r.left === null ? "–" : r.left < 0 ? `Over by ${rupees(-r.left)}` : rupees(r.left)}</b></td>
    </tr>
  );
}

/** Each division's monthly purchase budget against what is committed to vendors. */
export default function Budgets() {
  const { can } = useAuth();
  const [month, setMonth] = useState(monthStart(0));
  const state = useApi("/api/purchasing/budgets", { month });
  return (
    <>
      <div className="toolbar">
        <Seg label="Month" value={month} onChange={setMonth}
             options={[[monthStart(0), `This month · ${monthLabel(monthStart(0))}`], [monthStart(1), `Next · ${monthLabel(monthStart(1))}`]]} />
      </div>
      <section className="panel flush">
        <Async state={state}>
          {(d) => (
            <table className="dense">
              <thead><tr><th>Division</th><th className="n">Budget</th><th className="n">Committed</th>
                <th className="n c-min">Waiting approval</th><th className="n">Left</th></tr></thead>
              <tbody>{d.rows.map((r) => <Row key={`${month}-${r.division}-${r.budget}`} r={r} month={month} canSet={can("set_budget")} />)}</tbody>
            </table>)}
        </Async>
      </section>
    </>
  );
}
