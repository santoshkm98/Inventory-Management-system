import { Icon } from "../icons";

/** Where something stands, left to right. `steps` is [{key, label, state: "done" | "now" |
 * "todo", note}]. With `onPick`, reached steps can be opened. */
export default function StepBar({ steps, picked, onPick }) {
  return (
    <ol className="steps">
      {steps.map((s, i) => {
        const body = (
          <>
            <span className="step-dot">{s.state === "done" ? <Icon name="tick" size={14} /> : i + 1}</span>
            <span className="step-text"><b>{s.label}</b>{s.note && <small>{s.note}</small>}</span>
          </>);
        return (
          <li key={s.key} className={`st-${s.state}${picked === s.key ? " picked" : ""}`} aria-current={s.state === "now" ? "step" : undefined}>
            {onPick && s.state !== "todo"
              ? <button type="button" aria-pressed={picked === s.key} onClick={() => onPick(s.key)}>{body}</button>
              : <div>{body}</div>}
          </li>);
      })}
    </ol>
  );
}
