import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Icon } from "../icons";
import { api } from "../lib/api";
import { parse } from "../lib/markdown";

const KEEP_ANSWER = 1500; // an earlier answer is sent back shortened

function Inline({ parts }) {
  return parts.map((p, i) => {
    if (p.t === "b") return <b key={i}>{p.v}</b>;
    if (p.t === "link") return <Link key={i} to={p.href}>{p.v}</Link>;
    return <span key={i}>{p.v}</span>;
  });
}

function Markdown({ text }) {
  return parse(text).map((block, i) => {
    if (block.type === "p") return <p key={i}><Inline parts={block.parts} /></p>;
    if (block.type === "ul" || block.type === "ol") {
      const List = block.type;
      return <List key={i}>{block.items.map((item, k) => <li key={k}><Inline parts={item} /></li>)}</List>;
    }
    return (
      <div key={i} className="ask-t">
        <table>
          <thead><tr>{block.head.map((cell, k) => (
            <th key={k} style={{ textAlign: block.align[k] }}><Inline parts={cell} /></th>))}</tr></thead>
          <tbody>{block.rows.map((row, r) => (
            <tr key={r}>{row.map((cell, k) => (
              <td key={k} style={{ textAlign: block.align[k] }}><Inline parts={cell} /></td>))}</tr>))}</tbody>
        </table>
      </div>
    );
  });
}

const problem = (error) => {
  if (error.status === 503) return "The assistant isn't set up.";
  if (error.status === 429) return "The assistant is busy. Try again in a minute.";
  if (error.status === 0) return "Couldn't reach the server.";
  return "Couldn't answer.";
};

export default function AskPanel() {
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(null);
  const end = useRef(null);
  const field = useRef(null);

  useEffect(() => { end.current?.scrollIntoView?.({ block: "end" }); }, [messages, busy, failed, open]);
  useEffect(() => { if (open) field.current?.focus(); }, [open]);
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  const ask = async (history) => {
    setBusy(true);
    setFailed(null);
    try {
      const reply = await api.post("/api/assistant", {
        messages: history.slice(-40).map(({ role, content }) => ({
          role, content: role === "assistant" ? content.slice(0, KEEP_ANSWER) : content })) });
      setMessages([...history, { role: "assistant", content: reply.answer,
                                 sources: reply.sources, unverified: reply.unverified }]);
    } catch (error) {
      setFailed({ message: problem(error), retry: error.status !== 503, history });
    } finally {
      setBusy(false);
    }
  };

  const send = (event) => {
    event.preventDefault();
    const content = text.trim();
    if (!content || busy) return;
    const history = [...messages, { role: "user", content }];
    setMessages(history);
    setText("");
    ask(history);
  };

  const reset = () => { setMessages([]); setFailed(null); setText(""); field.current?.focus(); };

  return (
    <>
      {open && (
        <section className="ask" role="dialog" aria-label="Ask Stores">
          <header className="ask-h">
            <span className="ask-i"><Icon name="chat" size={16} /></span>
            <b>Ask Stores</b>
            <button type="button" className="ib" aria-label="New chat" onClick={reset}><Icon name="refresh" /></button>
            <button type="button" className="ib" aria-label="Close" onClick={() => setOpen(false)}><Icon name="x" /></button>
          </header>
          <div className="ask-b">
            {messages.map((m, i) => m.role === "user" ? (
              <div key={i} className="ask-m u">{m.content}</div>
            ) : (
              <div key={i} className="ask-m a">
                <Markdown text={m.content} />
                {m.unverified.length > 0 && (
                  <small className="ask-w">Not confirmed by the data: {m.unverified.join(", ")}</small>)}
                {m.sources.length > 0 && (
                  <div className="ask-s2">
                    <small>Check it on</small>
                    {m.sources.map((s) => <Link key={s.href} to={s.href} className="ask-src">{s.label}</Link>)}
                  </div>)}
              </div>
            ))}
            {busy && <div className="ask-d" role="status"><i /><i /><i /><span>Thinking</span></div>}
            {failed && (
              <div className="ask-e" role="alert">
                <span>{failed.message}</span>
                {failed.retry && <button type="button" className="btn s" onClick={() => ask(failed.history)}>Retry</button>}
              </div>
            )}
            <div ref={end} />
          </div>
          <form className="ask-f" onSubmit={send}>
            <label className="sr" htmlFor="ask-q">Question</label>
            <input id="ask-q" ref={field} type="text" placeholder="Ask anything" value={text}
                   maxLength={2000} onChange={(e) => setText(e.target.value)} autoComplete="off" />
            <button type="submit" className="btn p ask-s" aria-label="Send" disabled={busy || !text.trim()}>
              <Icon name="up" /></button>
          </form>
        </section>
      )}
      <button type="button" className="ask-fab" aria-label="Ask Stores" aria-expanded={open}
              onClick={() => setOpen((v) => !v)}><Icon name={open ? "x" : "chat"} size={22} /></button>
    </>
  );
}
