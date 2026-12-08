import { useEffect, useState } from "react";
import { Async, Field } from "../components/ui";
import { useApi } from "../hooks";
import { api, errorText } from "../lib/api";
import { dateTime } from "../lib/format";
import { useApp } from "../state";

function Form({ saved }) {
  const { bump, toast } = useApp();
  const [form, setForm] = useState({ mode: saved.mode, paused: saved.paused, reply_days: saved.reply_days });
  const [busy, setBusy] = useState(false);
  useEffect(() => setForm({ mode: saved.mode, paused: saved.paused, reply_days: saved.reply_days }), [saved.mode, saved.paused, saved.reply_days]);
  const save = async () => {
    setBusy(true);
    try {
      await api.post("/api/automation/settings", { ...form, reply_days: Number(form.reply_days) });
      toast("Settings saved");
      bump();
    } catch (e) {
      toast(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <section className="panel mb auto-form">
        <div className="ph"><h2>Preparing buying work</h2>
          {saved.changed_by && <span className="mu">Changed by {saved.changed_by}, {dateTime(saved.changed_at)}</span>}</div>
        <Field label="Mode">
          <select value={form.mode} onChange={(e) => setForm({ ...form, mode: e.target.value })}>
            <option value="trial">Trial: prepares drafts, nothing can be confirmed</option>
            <option value="on">On: prepares and waits for each confirmation</option>
            <option value="off">Off: nothing is prepared</option>
          </select></Field>
        <Field label="Days a vendor has to reply"><input type="number" min="1" max="30" value={form.reply_days}
               onChange={(e) => setForm({ ...form, reply_days: e.target.value })} /></Field>
        <label className="check"><input type="checkbox" checked={form.paused} onChange={(e) => setForm({ ...form, paused: e.target.checked })} /> Pause everything</label>
        <div><button type="button" className="btn p" disabled={busy} onClick={save}>Save settings</button></div>
      </section>
      <section className="panel"><div className="ph"><h2>Always needs a person</h2></div>
        <p className="mu">Nothing is sent by the app. Each message to a vendor is confirmed, sent from your own mail and marked as sent. Every vendor choice is approved by the Purchase Manager. These cannot be switched off.</p></section>
    </>
  );
}

export default function Automation() {
  const state = useApi("/api/automation/settings");
  return <Async state={state}>{(saved) => <Form saved={saved} />}</Async>;
}
