import { useNavigate } from "react-router-dom";
import { Icon } from "../icons";
import { api } from "../lib/api";
import { timeAgo } from "../lib/format";
import { useApi } from "../hooks";
import { useApp } from "../state";

const ICON = { item_low: "alert", item_out: "alert", request_raised: "doc", request_received: "recv" };
const TONE = { item_low: "alert", item_out: "alert", request_raised: "req", request_received: "recv" };

function target(note) {
  if (note.ref_type === "item") return `/stock/${note.ref_id}`;
  if (note.ref_type === "request") return `/purchasing/${note.ref_id}`;
  return null;
}

export default function Notifications({ onClose }) {
  const navigate = useNavigate();
  const { bump } = useApp();
  const list = useApi("/api/notifications", { page_size: 8 });
  const items = list.data?.items || [];

  const open = async (note) => {
    if (!note.read) { await api.post(`/api/notifications/${note.id}/read`); bump(); }
    onClose();
    const to = target(note);
    if (to) navigate(to);
  };

  const readAll = async () => {
    await api.post("/api/notifications/read-all");
    bump();
  };

  return (
    <>
      <h3>Notifications
        <button type="button" className="btn s" onClick={readAll}
                disabled={!list.data?.unread}>Mark all read</button></h3>
      {list.error && !list.data && (
        <div className="empty">Could not load. <button type="button" className="btn s"
                                                         onClick={list.reload}>Retry</button></div>
      )}
      {list.data && items.length === 0 && <div className="empty">No notifications</div>}
      {items.map((note) => (
        <button key={note.id} type="button" className={`nrow ${note.read ? "" : "unread"}`}
                onClick={() => open(note)}>
          <span className={`ei ev-${TONE[note.type]}`} style={{ display: "grid" }}>
            <Icon name={ICON[note.type]} size={16} /></span>
          <b>{note.message}<small style={{ display: "block", fontWeight: 400 }}>
            {timeAgo(note.created_at)}</small></b>
          {!note.read && <i className="udot" aria-label="Unread" />}
        </button>
      ))}
    </>
  );
}
