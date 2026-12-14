"use client";

import Link from "next/link";
import { MoneyText, PageHead } from "@/design/components";
import { ApiErrorView, LoadingState } from "@/design/states";
import { useApi } from "@/lib/useApi";

type Health = { tenants: number; tenants_with_pending_outbox: number; users: number };
type Metrics = { currency: string; mrr_minor: number; arr_minor: number; outstanding_minor: number; collected_minor: number; cancelled_subscriptions: number; definitions: Record<string, string> };

export default function PlatformOverview() {
  const h = useApi<Health>("/platform/health/summary");
  const m = useApi<Metrics>("/platform/billing/metrics");
  const pending = useApi<unknown[]>("/platform/entitlement-changes?status=pending_approval");
  return (
    <>
      <PageHead title="Manima Control Centre" crumbs={[{ label: "Control Centre" }]}>
        <p className="muted">Platform-wide view across institutions. Every figure is live from the API.</p>
      </PageHead>
      <section aria-labelledby="ops-h" className="card">
        <h2 id="ops-h" className="h3">Operations</h2>
        {h.loading ? <LoadingState /> : h.error ? <ApiErrorView error={h.error} onRetry={h.reload} /> : h.data && (
          <div className="kpi-grid">
            <div className="kpi card"><div className="kpi-label">Institutions</div><div className="kpi-value"><Link href="/platform/tenants">{h.data.tenants}</Link></div></div>
            <div className="kpi card"><div className="kpi-label">Users</div><div className="kpi-value">{h.data.users}</div></div>
            <div className="kpi card"><div className="kpi-label">Tenants with pending outbox</div><div className="kpi-value">{h.data.tenants_with_pending_outbox}</div></div>
            <div className="kpi card"><div className="kpi-label">Changes awaiting approval</div><div className="kpi-value"><Link href="/platform/approvals">{pending.data ? pending.data.length : "—"}</Link></div></div>
          </div>
        )}
      </section>
      <section aria-labelledby="rev-h" className="card" style={{ marginTop: 24 }}>
        <h2 id="rev-h" className="h3">SaaS revenue</h2>
        {m.loading ? <LoadingState /> : m.error ? <ApiErrorView error={m.error} onRetry={m.reload} /> : m.data && (
          <>
            <div className="kpi-grid">
              {([["MRR", m.data.mrr_minor, m.data.definitions.mrr], ["ARR", m.data.arr_minor, "MRR × 12"], ["Outstanding", m.data.outstanding_minor, m.data.definitions.outstanding], ["Collected", m.data.collected_minor, m.data.definitions.collected]] as const).map(([l, v, d]) => (
                <div className="kpi card" key={l}><div className="kpi-label">{l}</div><div className="kpi-value"><MoneyText minor={v} currency={m.data!.currency} /></div><p className="small muted">{d}</p></div>
              ))}
            </div>
            <p className="small muted">Cancelled subscriptions: {m.data.cancelled_subscriptions}. <Link href="/platform/billing">Open billing</Link></p>
          </>
        )}
      </section>
    </>
  );
}
