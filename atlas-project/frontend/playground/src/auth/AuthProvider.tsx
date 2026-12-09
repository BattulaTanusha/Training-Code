import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { authorizedFetch, clearTokens, getAccessToken, setTokens } from "./token";

type TokenResponse = {
  access_token: string;
  refresh_token: string;
  token_type: "bearer";
  expires_in: number;
  refresh_expires_in: number;
  username: string;
};

type AuthContextValue = {
  token: string | null;
  signIn: (username: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setTokenState] = useState<string | null>(() => getAccessToken());

  const signIn = useCallback(async (username: string, password: string) => {
    const response = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    if (!response.ok) {
      let message = "Sign-in failed. Check your username and password.";
      try {
        const body = (await response.json()) as { detail?: string };
        if (body.detail) message = body.detail;
      } catch {
        // Keep the generic message if the response is not JSON.
      }
      throw new Error(message);
    }
    const result = (await response.json()) as TokenResponse;
    setTokens(result);
    setTokenState(result.access_token);
  }, []);

  const signOut = useCallback(async () => {
    try {
      if (getAccessToken()) await authorizedFetch("/api/auth/logout", { method: "POST" });
    } finally {
      clearTokens();
      setTokenState(null);
    }
  }, []);

  useEffect(() => {
    const expired = () => setTokenState(null);
    const updated = () => setTokenState(getAccessToken());
    window.addEventListener("auth:expired", expired);
    window.addEventListener("auth:tokens-updated", updated);
    return () => {
      window.removeEventListener("auth:expired", expired);
      window.removeEventListener("auth:tokens-updated", updated);
    };
  }, []);

  const value = useMemo(() => ({ token, signIn, signOut }), [token, signIn, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}
