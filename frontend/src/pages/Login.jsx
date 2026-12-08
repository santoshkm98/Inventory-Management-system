import { useRef, useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import { errorText } from "../lib/api";

// The demo people from the seed. Their roles decide what the app lets them do.
const ROLES = [
  { role: "Store Manager", name: "Alex Morgan", email: "alex.morgan@example.test",
    can: "Raise requests, receive goods, dispatch orders" },
  { role: "Procurement", name: "Sam Rivera", email: "sam.rivera@example.test",
    can: "Check the need, get quotes, negotiate, issue purchase orders" },
  { role: "Purchase Manager", name: "Morgan Ellis", email: "morgan.ellis@example.test",
    can: "Approve or reject every award" },
  { role: "Production", name: "Jamie Lee", email: "jamie.lee@example.test",
    can: "Raise requests, run batches" },
  { role: "Admin", name: "Casey Brooks", email: "casey.brooks@example.test",
    can: "Oversee: sees everything, buys and approves nothing" },
  { role: "Viewer", name: "Riley Chen", email: "riley.chen@example.test",
    can: "View only, no prices" },
  { role: "Engineer", name: "Drew Parker", email: "drew.parker@example.test",
    can: "Keep part specifications, approve alternatives" },
  { role: "Quality", name: "Quinn Avery", email: "quinn.avery@example.test",
    can: "Approve or reject alternatives" },
];

const initials = (name) => name.split(" ").map((w) => w[0]).join("");

export default function Login({ demoPassword = import.meta.env.VITE_DEMO_PASSWORD }) {
  const { user, signIn } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const passwordRef = useRef(null);

  if (user) return <Navigate to="/" replace />;

  const choose = (person) => {
    setEmail(person.email);
    setError("");
    if (demoPassword) {
      setPassword(demoPassword);
    } else {
      setPassword("");
      passwordRef.current?.focus();
    }
  };

  const submit = async (event) => {
    event.preventDefault();
    if (!email.trim() || !password) {
      setError("Enter your email and password.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await signIn(email.trim(), password);
      navigate("/", { replace: true });
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <form className="lcard" onSubmit={submit} noValidate>
        <div className="brand"><i>S</i>Stores</div>
        <div className="lhead">
          <h1>Sign in</h1>
          <p className="lsub">Choose a role to try the app.</p>
        </div>
        <div className="roles" role="group" aria-label="Demo roles">
          {ROLES.map((person) => (
            <button key={person.email} type="button" className="role"
                    aria-pressed={email === person.email} onClick={() => choose(person)}>
              <span className="av">{initials(person.name)}</span>
              <span className="role-text">
                <span className="role-line"><b>{person.role}</b><span>{person.name}</span></span>
                <small>{person.can}</small>
              </span>
            </button>
          ))}
        </div>
        <div className="lfields">
          <label className="fld"><span>Email</span>
            <input type="email" value={email} autoComplete="username"
                   onChange={(e) => setEmail(e.target.value)} /></label>
          <label className="fld"><span>Password</span>
            <input type="password" value={password} autoComplete="current-password"
                   ref={passwordRef} onChange={(e) => setPassword(e.target.value)} /></label>
        </div>
        <div className="lerr" role="alert">{error}</div>
        <button className="btn p block" type="submit" disabled={busy}>Sign in</button>
      </form>
    </div>
  );
}
