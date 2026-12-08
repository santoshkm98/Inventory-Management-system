import { useState } from "react";
import { Link } from "react-router-dom";
import AlternativeCard from "../components/AlternativeCard";
import { Async, Empty, Seg } from "../components/ui";
import { useApi } from "../hooks";

const SHOW = { open: (a) => a.state === "waiting" || a.state === "test", approved: (a) => a.state === "approved",
               all: () => true };

/** Alternative parts: what waits for Engineering and Quality, and what is approved. */
export default function Alternatives() {
  const state = useApi("/api/alternatives");
  const [show, setShow] = useState("open");
  return (
    <Async state={state}>
      {(data) => {
        const rows = data.rows.filter(SHOW[show]);
        return (
          <>
            <div className="toolbar">
              <Seg label="Show" value={show} onChange={setShow} options={[
                ["open", "Waiting", data.rows.filter(SHOW.open).length],
                ["approved", "Approved", data.rows.filter(SHOW.approved).length],
                ["all", "All", data.rows.length]]} />
            </div>
            <section className="panel">
              {rows.length === 0 ? <Empty>Nothing here</Empty> : rows.map((a) => <AlternativeCard key={a.id} a={a} startOpen={show === "open"} />)}
            </section>
            <p className="mu" style={{ marginTop: 12 }}>Add specifications and propose an alternative from the part's page in <Link className="et" to="/stock">Stock</Link>.</p>
          </>);
      }}
    </Async>
  );
}
