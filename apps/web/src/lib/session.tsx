"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { ApiError, api, setCsrf } from "./api";
import type { Capabilities, Me } from "./types";

type SessionCtx = { me: Me; caps: Capabilities | null; refresh: () => Promise<void>; logout: () => Promise<void> };
const Ctx = createContext<SessionCtx | null>(null);

export function useSession(): SessionCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useSession outside SessionProvider");
  return c;
}

export function SessionProvider({ children, require }: { children: ReactNode; require: "tenant" | "platform" | "any" }) {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [caps, setCaps] = useState<Capabilities | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const m = await api<Me>("/me");
      setCsrf(m.csrf_token);
      const next = encodeURIComponent(window.location.pathname);
      if (m.privileged && !m.mfa_verified) {
        router.replace(`/login?step=mfa&next=${next}`);
        return;
      }
      if (require === "platform" && !m.is_platform) {
        setError("This area is the Manima Control Centre. Sign in with a Manima account.");
        return;
      }
      if (require === "tenant" && m.is_platform) {
        router.replace("/platform");
        return;
      }
      setMe(m);
      if (!m.is_platform) setCaps(await api<Capabilities>("/me/capabilities"));
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        router.replace(`/login?next=${encodeURIComponent(window.location.pathname)}`);
        return;
      }
      setError((e as Error).message);
    }
  }, [router, require]);

  useEffect(() => {
    // Session bootstrap fetch; state updates happen after the request resolves.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    refresh();
  }, [refresh]);

  const logout = useCallback(async () => {
    try {
      await api("/auth/logout", { method: "POST" });
    } finally {
      setCsrf(null);
      router.replace("/login");
    }
  }, [router]);

  if (error)
    return (
      <main className="auth-wrap">
        <div className="auth-card" role="alert">
          <h1>Access not available</h1>
          <p>{error}</p>
          <a className="btn btn-secondary" href="/login">Go to sign in</a>
        </div>
      </main>
    );
  if (!me)
    return (
      <main className="auth-wrap" aria-busy="true">
        <p role="status">Loading your workspace…</p>
      </main>
    );
  return <Ctx.Provider value={{ me, caps, refresh, logout }}>{children}</Ctx.Provider>;
}
