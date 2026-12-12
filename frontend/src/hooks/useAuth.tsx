import { useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  fetchCurrentUser,
  loginRequest,
  logoutRequest,
  refreshTokenRequest,
  registerRequest,
} from "../api/auth";
import { ApiError, registerRefreshHandler } from "../api/client";
import type { LoginInput, RegisterInput, UserResponse } from "../api/types";

const SESSION_HINT_KEY = "rag_assistant_has_session";

interface RestoredSession {
  accessToken: string;
  profile: UserResponse;
}

let inFlightStartupRestore: Promise<RestoredSession> | null = null;

function restoreSessionOnce(): Promise<RestoredSession> {
  if (!inFlightStartupRestore) {
    inFlightStartupRestore = (async () => {
      const tokenResp = await refreshTokenRequest();
      const profile = await fetchCurrentUser(tokenResp.access_token);
      return { accessToken: tokenResp.access_token, profile };
    })().finally(() => {
      inFlightStartupRestore = null;
    });
  }
  return inFlightStartupRestore;
}

function getSessionHint(): boolean {
  if (typeof window === "undefined") {
    return false;
  }
  try {
    return window.localStorage.getItem(SESSION_HINT_KEY) === "1";
  } catch {
    return false;
  }
}

function setSessionHint(active: boolean): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    if (active) {
      window.localStorage.setItem(SESSION_HINT_KEY, "1");
    } else {
      window.localStorage.removeItem(SESSION_HINT_KEY);
    }
  } catch {
    // Ignore storage failures in restricted browsing contexts.
  }
}

interface AuthContextValue {
  user: UserResponse | null;
  token: string | null;
  isAuthenticated: boolean;
  isAdmin: boolean;
  isInitializing: boolean;
  login: (input: LoginInput) => Promise<UserResponse>;
  register: (input: RegisterInput) => Promise<UserResponse>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<UserResponse | null>(null);
  const [isInitializing, setIsInitializing] = useState<boolean>(() => getSessionHint());

  const refreshAccessToken = useCallback(async (): Promise<string | null> => {
    try {
      const tokenResp = await refreshTokenRequest();
      setToken(tokenResp.access_token);
      setSessionHint(true);
      return tokenResp.access_token;
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        setSessionHint(false);
        setToken(null);
        setUser(null);
        queryClient.clear();
      }
      return null;
    }
  }, [queryClient]);

  useEffect(() => {
    registerRefreshHandler(refreshAccessToken);
    return () => {
      registerRefreshHandler(null);
    };
  }, [refreshAccessToken]);

  useEffect(() => {
    if (!getSessionHint()) {
      return;
    }
    let cancelled = false;
    const restoreSession = async () => {
      try {
        const { accessToken, profile } = await restoreSessionOnce();
        if (!cancelled) {
          setToken(accessToken);
          setUser(profile);
          setSessionHint(true);
        }
      } catch (err) {
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          setSessionHint(false);
        }
        if (!cancelled) {
          setToken(null);
          setUser(null);
        }
      } finally {
        if (!cancelled) {
          setIsInitializing(false);
        }
      }
    };
    void restoreSession();
    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(
    async (input: LoginInput): Promise<UserResponse> => {
      const tokenResp = await loginRequest(input);
      const profile = await fetchCurrentUser(tokenResp.access_token);
      queryClient.clear();
      setSessionHint(true);
      setToken(tokenResp.access_token);
      setUser(profile);
      return profile;
    },
    [queryClient],
  );

  const register = useCallback(async (input: RegisterInput): Promise<UserResponse> => {
    return registerRequest(input);
  }, []);

  const logout = useCallback(() => {
    setSessionHint(false);
    setToken(null);
    setUser(null);
    queryClient.clear();
    void logoutRequest().catch(() => undefined);
  }, [queryClient]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      token,
      isAuthenticated: Boolean(token && user),
      isAdmin: user?.role === "admin",
      isInitializing,
      login,
      register,
      logout,
    }),
    [user, token, isInitializing, login, register, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside an AuthProvider.");
  }
  return ctx;
}
