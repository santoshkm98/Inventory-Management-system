import { Fragment, useState } from "react";
import { useAuth } from "../auth";
import { api, errorText } from "../lib/api";
import { dateShort, plural } from "../lib/format";
import { downloadDraft, openDraft } from "../lib/mail";
import { useApp } from "../state";
import AiChip from "./AiChip";
import { Chip, Empty, Field } from "./ui";

const KIND = { enquiry: "Enquiry", counter: "Counter-offer", reminder: "Reminder",
               followup: "Delivery follow-up", po: "Purchase order" };
const STATE = { to_confirm: ["low", "To confirm"], ready: ["r-requested", "Ready to send"],
                skipped: ["r-cancelled", "Skipped"] };

function Editor({ draft, editable, onSave, onSkip, onClose, busy }) {
  const { toast } = useApp();
  const start = { to: draft.to, subject: draft.subject, body: draft.body, reply_by: draft.reply_by };
  const [form, setForm] = useState(start);
  const changed = Object.keys(start).some((k) => form[k] !== start[k]);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });
  const copy = async () => {
    try { await navigator.clipboard.writeText(form.body); toast("Message copied"); } catch { toast("Copying is not available here. Select the text and copy it."); }
  };
  return (
    <div className="draft-ed">
      <div className="draft-head">
        <Field label="To"><input type="email" value={form.to} onChange={set("to")} readOnly={!editable} placeholder="Add the vendor's email" /></Field>
        {(draft.kind === "enquiry" || draft.kind === "reminder") && (
          <Field label="Reply by"><input type="date" value={form.reply_by} onChange={set("reply_by")} readOnly={!editable} /></Field>)}
      </div>
      <Field label="Subject"><input type="text" value={form.subject} onChange={set("subject")} readOnly={!editable} maxLength={200} /></Field>
      {draft.kind === "counter" && <p className="mu">{draft.why}</p>}
      {draft.origin === "ai" && <span><AiChip /> <span className="mu">subject and message wording. Read it before confirming.</span></span>}
      <Field label="Message"><textarea value={form.body} onChange={set("body")} readOnly={!editable} maxLength={6000}
                                        rows={Math.min(22, form.body.split("\n").length + 1)} /></Field>
      <div className="draft-actions">
        {editable && changed && <button type="button" className="btn s p" disabled={busy} onClick={() => onSave(form)}>Save changes</button>}
        <button type="button" className="btn s" onClick={onClose}>{changed ? "Discard changes" : "Close"}</button>
        <button type="button" className="btn s" onClick={copy}>Copy message</button>
        <button type="button" className="btn s" onClick={() => downloadDraft({ ...form, name: `${KIND[draft.kind]} ${draft.supplier}` })}>Download draft file</button>
        {editable && draft.state === "to_confirm" && !changed && <button type="button" className="btn s" disabled={busy} onClick={onSkip}>Skip this message</button>}
        {editable && changed && draft.state === "ready" && <span className="mu">Saving means it needs confirming again.</span>}
      </div>
    </div>
  );
}

/** Every message to a vendor that is waiting, one row each. Sent ones leave the table. */
export default function Enquiries({ w, can, onAsk, onPlan }) {
  const { can: allowed } = useAuth();
  const { bump, toast } = useApp();
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const auto = w.automation;
  const rows = auto.drafts.filter((d) => d.state !== "sent");
  const writes = allowed("manage_rfq") && (w.status === "requested" || w.status === "ordered");
  const asking = w.stage === "to_quote" || w.stage === "quoting";
  const acts = writes && auto.can_act;
  const waiting = rows.filter((d) => d.state === "to_confirm");

  const run = async (path, body, message) => {
    setBusy(true);
    try {
      await api.post(path, body);
      if (message) toast(message);
      setOpen(null);
    } catch (e) {
      toast(errorText(e));
    } finally {
      setBusy(false);
      bump();
    }
  };
  const send = async (draft) => toast(await openDraft(draft));

  if (!rows.length && !(auto.status?.code === "working")) return null;
  return (
    <section className="panel mb" id="enquiries">
      <div className="ph"><h2>Messages to vendors</h2>
        <span className="by">
          {acts && waiting.length > 1 && (
            <button type="button" className="btn s p" disabled={busy}
                    onClick={() => run("/api/automation/drafts/confirm", { draft_ids: waiting.map((d) => d.id) }, `${plural(waiting.length, "message")} confirmed`)}>
              Confirm all {waiting.length}</button>)}
          {asking && !w.rfqs.length && can.send_rfq && allowed("use_agents") && <button type="button" className="btn s" onClick={onPlan}>Who to ask</button>}
          {asking && !w.rfqs.length && can.send_rfq && <button type="button" className="btn s" onClick={onAsk}>Ask a vendor</button>}
        </span></div>
      {writes && !auto.can_act && rows.length > 0 && (
        <p className="note-line">{auto.paused ? "Automatic preparation is paused." : "Trial mode: you can read and edit the messages, but not confirm them."} An Admin changes this under Automatic preparation in the profile menu.</p>)}
      {rows.length === 0 ? <Empty>Preparing the messages</Empty> : (
        <table className="dense drafts">
          <thead><tr><th>Vendor and email</th><th>Message</th><th className="c-cr">Reply by</th>
            <th>Status</th><th className="act">Actions</th></tr></thead>
          <tbody>
            {rows.map((d) => (
              <Fragment key={d.id}>
                <tr className={open === d.id ? "open" : ""}>
                  <td className="nm"><b>{d.supplier}</b>
                    <small className="plain brk">{d.to || <span className="due over">No email saved</span>}</small>
                    <small className="plain">{d.why}</small></td>
                  <td className="nm"><b>{KIND[d.kind]}</b><small className="plain">{d.subject}</small>
                    {(d.origin === "ai" || d.edited_by) && <small className="plain">{d.origin === "ai" && <AiChip />}{d.edited_by ? ` Edited by ${d.edited_by}` : ""}</small>}</td>
                  <td className="mu c-cr">{d.kind === "enquiry" || d.kind === "reminder" ? dateShort(d.reply_by) : "–"}</td>
                  <td><Chip cls={STATE[d.state][0]} label={STATE[d.state][1]} />
                    {d.confirmed_by && <small className="plain">by {d.confirmed_by}</small>}</td>
                  <td className="act"><span className="draft-btns">
                    <button type="button" className="btn s" aria-expanded={open === d.id} onClick={() => setOpen(open === d.id ? null : d.id)}>
                      {writes ? "View and edit" : "View"}</button>
                    {acts && d.state === "to_confirm" && (
                      <button type="button" className="btn s p" disabled={busy}
                              onClick={() => run("/api/automation/drafts/confirm", { draft_ids: [d.id] }, `${KIND[d.kind]} to ${d.supplier} confirmed`)}>Confirm</button>)}
                    {writes && d.state === "ready" && (
                      <>
                        <button type="button" className="btn s p" onClick={() => send(d)}>Send</button>
                        <button type="button" className="btn s" disabled={busy}
                                onClick={() => run(`/api/automation/drafts/${d.id}/sent`, {}, `${KIND[d.kind]} to ${d.supplier} marked as sent`)}>Mark as sent</button>
                      </>)}
                  </span></td>
                </tr>
                {open === d.id && (
                  <tr className="fcd"><td colSpan={5}>
                    <Editor draft={d} editable={writes} busy={busy} onClose={() => setOpen(null)}
                            onSave={(form) => run(`/api/automation/drafts/${d.id}/save`, form, "Draft saved")}
                            onSkip={() => run(`/api/automation/drafts/${d.id}/skip`, {}, `${d.supplier} skipped`)} />
                  </td></tr>)}
              </Fragment>))}
          </tbody>
        </table>)}
    </section>
  );
}
