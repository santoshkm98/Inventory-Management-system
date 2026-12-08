import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

const AppContext = createContext({
  version: 0, bump: () => {}, toast: () => {}, theme: "light", toggleTheme: () => {},
});
export const useApp = () => useContext(AppContext);

function read(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* storage can be blocked */
  }
}

export function AppProvider({ children }) {
  const [version, setVersion] = useState(0);
  const [message, setMessage] = useState("");
  const [theme, setTheme] = useState(() => read("stores-theme") || "light");
  const timer = useRef(null);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    write("stores-theme", theme);
  }, [theme]);

  const bump = useCallback(() => setVersion((v) => v + 1), []);
  const toast = useCallback((text) => {
    setMessage(text);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setMessage(""), 3400);
  }, []);
  const toggleTheme = useCallback(() => setTheme((t) => (t === "dark" ? "light" : "dark")), []);

  const value = useMemo(() => ({ version, bump, toast, theme, toggleTheme }),
    [version, bump, toast, theme, toggleTheme]);

  return (
    <AppContext.Provider value={value}>
      {children}
      <div id="toast" className={message ? "on" : ""} role="status">{message}</div>
    </AppContext.Provider>
  );
}
