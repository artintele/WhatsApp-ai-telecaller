import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { ApiError, api } from "../api/client";
import type { Operator } from "../api/types";

interface AuthState {
  operator: Operator | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthState | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [operator, setOperator] = useState<Operator | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api
      .me()
      .then(setOperator)
      .catch((err) => {
        if (!(err instanceof ApiError && err.status === 401)) console.error(err);
        setOperator(null);
      })
      .finally(() => setLoading(false));
  }, []);

  const login = async (username: string, password: string) => {
    await api.login(username, password);
    setOperator(await api.me());
  };

  const logout = async () => {
    await api.logout();
    setOperator(null);
  };

  return <AuthContext.Provider value={{ operator, loading, login, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
