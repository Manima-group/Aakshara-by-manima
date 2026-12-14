import Constants from "expo-constants";
import { clearToken, getToken } from "../auth/secureStore";

/** Typed API client for the mobile app. Uses bearer tokens (login with client: "mobile"); no cookies, no caching. */
const ORIGIN: string = (Constants.expoConfig?.extra as { apiOrigin?: string } | undefined)?.apiOrigin ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public requestId?: string) { super(message); }
}

export type LoginOut = { mfa_required: boolean; mfa_enrolment_required: boolean; csrf_token: string; token: string | null;
  tenant: { slug: string; name: string; edition: "school" | "college" } | null;
  memberships: { tenant_slug: string; tenant_name: string; edition: string; roles: string[] }[] };
export type Me = { user_id: string; name: string; email: string; is_platform: boolean; privileged: boolean; mfa_verified: boolean;
  roles: string[]; tenant: { slug: string; name: string; edition: string } | null };
export type Capabilities = { features: Record<string, { state: string; reason?: string }>; permissions: string[] };

export async function api<T>(path: string, init: { method?: string; body?: unknown; token?: string | null } = {}): Promise<T> {
  const token = init.token !== undefined ? init.token : await getToken();
  const res = await fetch(`${ORIGIN}/api/v1${path}`, {
    method: init.method ?? (init.body !== undefined ? "POST" : "GET"),
    headers: { Accept: "application/json", ...(init.body !== undefined ? { "Content-Type": "application/json" } : {}), ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  if (res.status === 401) await clearToken();
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    const e = (data as { error?: { code?: string; message?: string; request_id?: string } } | null)?.error;
    throw new ApiError(res.status, e?.code ?? "error", e?.message ?? `Request failed (${res.status})`, e?.request_id);
  }
  return data as T;
}

export const login = (email: string, password: string, tenant_slug?: string) =>
  api<LoginOut>("/auth/login", { body: { email, password, portal: "institution", tenant_slug, client: "mobile" }, token: null });
export const verifyMfa = (code: string) => api<{ mfa_verified: boolean }>("/auth/mfa/verify", { body: { code } });
export const me = () => api<Me>("/me");
export const capabilities = () => api<Capabilities>("/me/capabilities");
export const logout = async () => { try { await api("/auth/logout", { body: {} }); } finally { await clearToken(); } };
