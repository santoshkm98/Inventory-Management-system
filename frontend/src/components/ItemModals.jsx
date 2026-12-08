import { useState } from "react";
import { Field, Modal } from "./ui";
import { api, errorText } from "../lib/api";
import { useApp } from "../state";

function useSubmit(onDone, success) {
  const { bump, toast } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (call) => {
    setBusy(true);
    setError("");
    try {
      const result = await call();
      bump();
      toast(success(result));
      onDone();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };
  return { busy, error, run, fail: setError };
}

const whole = (text) => /^-?\d+$/.test(text.trim());

export function AdjustModal({ item, onClose }) {
  const [qty, setQty] = useState("");
  const [reason, setReason] = useState("");
  const { busy, error, run, fail } = useSubmit(onClose, (r) =>
    `Adjusted ${item.name}: ${r.entry.qty > 0 ? "+" : "−"}${Math.abs(r.entry.qty)}`);
  const submit = () => {
    if (!whole(qty) || Number(qty) === 0) return fail("Enter a whole number that is not zero.");
    if (!reason.trim()) return fail("A reason is required.");
    return run(() => api.post(`/api/stock/${item.id}/adjustments`, {
      qty: Number(qty), reason: reason.trim() }));
  };
  return (
    <Modal title="Adjust stock" onClose={onClose} onSubmit={submit} submitLabel="Save adjustment"
           busy={busy} error={error}>
      <Field label="Change"><input type="text" inputMode="numeric" value={qty} placeholder="−20 or 50"
                                   onChange={(e) => setQty(e.target.value)} /></Field>
      <Field label="Reason"><input type="text" value={reason} maxLength={300}
                                   onChange={(e) => setReason(e.target.value)} /></Field>
    </Modal>
  );
}

export function MinLevelModal({ item, onClose }) {
  const [level, setLevel] = useState(String(item.min_level));
  const [reason, setReason] = useState("");
  const { busy, error, run, fail } = useSubmit(onClose, () => `Min level of ${item.name} updated`);
  const submit = () => {
    if (!/^\d+$/.test(level.trim())) return fail("Enter a whole number from 0 to 1,000,000.");
    if (!reason.trim()) return fail("A reason is required.");
    return run(() => api.patch(`/api/stock/${item.id}/min-level`, {
      min_level: Number(level), reason: reason.trim() }));
  };
  return (
    <Modal title="Min level" onClose={onClose} onSubmit={submit} submitLabel="Save" busy={busy}
           error={error}>
      <Field label="Min level"><input type="text" inputMode="numeric" value={level}
                                      onChange={(e) => setLevel(e.target.value)} /></Field>
      <Field label="Reason"><input type="text" value={reason} maxLength={300}
                                   onChange={(e) => setReason(e.target.value)} /></Field>
    </Modal>
  );
}

export function OpeningModal({ item, onClose }) {
  const [qty, setQty] = useState("");
  const { busy, error, run, fail } = useSubmit(onClose, () => `Opening stock entered for ${item.name}`);
  const submit = () => {
    if (!/^\d+$/.test(qty.trim()) || Number(qty) < 1) return fail("Enter a whole number from 1 to 1,000,000.");
    return run(() => api.post(`/api/stock/${item.id}/opening`, { qty: Number(qty) }));
  };
  return (
    <Modal title="Opening stock" onClose={onClose} onSubmit={submit} submitLabel="Save" busy={busy}
           error={error}>
      <Field label="Quantity"><input type="text" inputMode="numeric" value={qty}
                                    onChange={(e) => setQty(e.target.value)} /></Field>
    </Modal>
  );
}
