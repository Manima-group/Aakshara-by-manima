/** Same-origin API client. Cookies are HttpOnly; the CSRF token is kept in memory/sessionStorage only. */
export class ApiError extends Error {
  status: number;
  code: string;
  requestId?: string;
  details?: unknown;
  constructor(status: number, code: string, message: string, requestId?: string, details?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }
}

const CSRF_KEY = "aak_csrf";
let csrf: string | null = null;

export function setCsrf(token: string | null) {
  csrf = token;
  if (typeof window !== "undefined") {
    if (token) sessionStorage.setItem(CSRF_KEY, token);
    else sessionStorage.removeItem(CSRF_KEY);
  }
}

function getCsrf(): string | null {
  if (csrf) return csrf;
  if (typeof window !== "undefined") csrf = sessionStorage.getItem(CSRF_KEY);
  return csrf;
}

type Opts = { method?: string; body?: unknown; headers?: Record<string, string>; query?: Record<string, string | number | undefined | null> };

export function qs(query?: Opts["query"]): string {
  if (!query) return "";
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export async function api<T = unknown>(path: string, opts: Opts = {}): Promise<T> {
  const method = (opts.method ?? (opts.body !== undefined ? "POST" : "GET")).toUpperCase();
  const headers: Record<string, string> = { Accept: "application/json", ...(opts.headers ?? {}) };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && method !== "HEAD") {
    const t = getCsrf();
    if (t) headers["X-CSRF-Token"] = t;
  }
  const res = await fetch(`/api/v1${path}${qs(opts.query)}`, {
    method,
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    credentials: "same-origin",
    cache: "no-store",
  });
  const rid = res.headers.get("x-request-id") ?? undefined;
  let data: unknown = null;
  const text = await res.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    const e = (data as { error?: { code?: string; message?: string; request_id?: string; details?: unknown } })?.error;
    throw new ApiError(res.status, e?.code ?? `http_${res.status}`, e?.message ?? "Request failed", e?.request_id ?? rid, e?.details);
  }
  return data as T;
}

export function newIdempotencyKey(): string {
  return crypto.randomUUID();
}

/** POST that returns a file (e.g. CSV export): saves it through a temporary link. Errors surface as ApiError. */
export async function apiDownload(path: string, body: unknown, filename: string): Promise<void> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const t = getCsrf();
  if (t) headers["X-CSRF-Token"] = t;
  const res = await fetch(`/api/v1${path}`, { method: "POST", headers, body: JSON.stringify(body), credentials: "same-origin", cache: "no-store" });
  if (!res.ok) {
    let e: { code?: string; message?: string; request_id?: string; details?: unknown } | undefined;
    try { e = (await res.json())?.error; } catch { e = undefined; }
    throw new ApiError(res.status, e?.code ?? `http_${res.status}`, e?.message ?? "Request failed", e?.request_id, e?.details);
  }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Multipart upload (FormData) with the CSRF header; JSON response. */
export async function apiUpload<T = unknown>(path: string, form: FormData): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const t = getCsrf();
  if (t) headers["X-CSRF-Token"] = t;
  const res = await fetch(`/api/v1${path}`, { method: "POST", headers, body: form, credentials: "same-origin", cache: "no-store" });
  let data: unknown = null;
  try { data = await res.json(); } catch { data = null; }
  if (!res.ok) {
    const e = (data as { error?: { code?: string; message?: string; request_id?: string; details?: unknown } })?.error;
    throw new ApiError(res.status, e?.code ?? `http_${res.status}`, e?.message ?? "Upload failed", e?.request_id, e?.details);
  }
  return data as T;
}
