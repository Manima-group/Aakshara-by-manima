"use client";

import { use, useEffect, useState } from "react";
import { PublicPage } from "@/components/public/SiteChrome";
import { ApiError, api } from "@/lib/api";
import { StatusBadge } from "@/design/components";

type Result = Record<string, string | number | null>;

export default function Verify({ params }: { params: Promise<{ token: string }> }) {
  const { token } = use(params);
  const [res, setRes] = useState<Result | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api<Result>(`/verify/${encodeURIComponent(token)}`)
      .then(setRes)
      .catch((e) => setErr(e instanceof ApiError && e.status === 404 ? "No document matches this verification code, or it is no longer valid." : e instanceof ApiError && e.code === "rate_limited" ? "Too many checks. Please wait a minute." : "Verification is temporarily unavailable."));
  }, [token]);
  return (
    <PublicPage>
      <section className="band band-tint">
        <div className="wrap" style={{ maxWidth: 640 }}>
          <p className="eyebrow">Document verification</p>
          <h1 className="serif" style={{ fontSize: 34 }}>Verify a receipt or certificate</h1>
          <div className="card" aria-live="polite">
            {!res && !err && <p role="status">Checking…</p>}
            {err && <p role="alert">{err}</p>}
            {res && (
              <dl>
                {Object.entries(res).map(([k, val]) => (
                  <div key={k} style={{ display: "flex", gap: 12, padding: "6px 0" }}>
                    <dt style={{ fontWeight: 600, minWidth: 160 }}>{k.replace(/_/g, " ")}</dt>
                    <dd style={{ margin: 0 }}>{k === "status" ? <StatusBadge status={String(val)} /> : String(val ?? "—")}</dd>
                  </div>
                ))}
              </dl>
            )}
            <p className="meta">Only minimal authenticity details are shown. The full document is available to authorised users after sign-in.</p>
          </div>
        </div>
      </section>
    </PublicPage>
  );
}
