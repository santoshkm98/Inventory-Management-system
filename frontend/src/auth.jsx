import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, getToken, onSignedOut, setToken } from "./lib/api";

export const AuthContext = createContext({
  user: null, ready: true, signIn: async () => {}, signOut: () => {}, can: () => false,
});
export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [ready, setReady] = useState(!getToken());

  useEffect(() => {
    onSignedOut(() => setUser(null));
    if (!getToken()) return undefined;
    let live = true;
    api.get("/api/auth/me")
      .then((me) => live && setUser(me))
      .catch(() => setToken(null))
      .finally(() => live && setReady(true));
    return () => { live = false; };
  }, []);

  const signIn = useCallback(async (email, password) => {
    const data = await api.post("/api/auth/login", { email, password });
    setToken(data.access_token);
    const me = await api.get("/api/auth/me");
    setUser(me);
    return me;
  }, []);

  const signOut = useCallback(() => {
    setToken(null);
    setUser(null);
  }, []);

  const value = useMemo(() => ({
    user, ready, signIn, signOut, can: (action) => !!user && user.actions.includes(action),
  }), [user, ready, signIn, signOut]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
