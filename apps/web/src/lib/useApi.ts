"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "./api";

/** Load a GET endpoint with loading/error state. `path` null skips loading. */
export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState<boolean>(!!path);
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  useEffect(() => {
    if (!path) return;
    let alive = true;
    // Reset request state when the path changes (fetch-on-render pattern).
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLoading(true);
    setError(null);
    api<T>(path)
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(e))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [path, tick]);
  return { data, error, loading, reload, setData };
}

/** Turn an API validation_failed error into a field → message map. */
export function fieldErrors(e: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  const d = (e as { details?: unknown })?.details;
  if (Array.isArray(d)) for (const x of d as { field?: string; message?: string }[]) if (x?.field) out[x.field] = x.message ?? "Invalid value";
  return out;
}
