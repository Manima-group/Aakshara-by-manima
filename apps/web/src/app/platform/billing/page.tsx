"use client";

import { useState } from "react";
import { Field, MoneyText, PageHead } from "@/design/components";
import { DataTable } from "@/design/DataTable";
import { ApiErrorView, LoadingState } from "@/design/states";
import { PCRUMB, ReasonAction, post } from "@/components/platform/common";
import { useApi } from "@/lib/useApi";

type Metrics = { currency: string; mrr_minor: number; arr_minor: number; outstanding_minor: number; collected_minor: number; cancelled_subscriptions: number; definitions: Record<string, string> };
type Inv = { id: string; number: string; tenant_id: string; kind: string; status: string; currency: string; total_minor: number; paid_minor: number; credited_minor: number; due_at: string | null };

export default function BillingPage() {
  const m = useApi<Metrics>("/platform/billing/metrics");
  const [reload, setReload] = useState(0);
  const [amt, setAmt] = useState("");
  const [lifecycle, setLifecycle] = useState<unknown>(null);
  return (
    <>
      <PageHead title="SaaS billing" crumbs={[PCRUMB, { label: "Billing" }]}
        actions={<ReasonAction requireReason={false} label="Run billing lifecycle" title="Run dunning and renewal lifecycle now?" onSubmit={async () => { setLifecycle(await post("/platform/billing/run-lifecycle", {})); m.reload(); setReload((n) => n + 1); }} />} />
      {lifecycle ? <pre className="card small" aria-label="Lifecycle run result">{JSON.stringify(lifecycle, null, 2)}</pre> : null}
      <section className="card" aria-labelledby="bm-h">
        <h2 id="bm-h" className="h3">Metrics</h2>
        {m.loading ? <LoadingState /> : m.error ? <ApiErrorView error={m.error} /> : m.data && (
          <div className="kpi-grid">
            {([["MRR", m.data.mrr_minor], ["ARR", m.data.arr_minor], ["Outstanding", m.data.outstanding_minor], ["Collected", m.data.collected_minor]] as const).map(([l, v]) => (
              <div className="kpi card" key={l}><div className="kpi-label">{l}</div><div className="kpi-value"><MoneyText minor={v} currency={m.data!.currency} /></div></div>
            ))}
          </div>
        )}
      </section>
      <section style={{ marginTop: 24 }} aria-labelledby="inv-h">
        <h2 id="inv-h" className="h3">Invoices</h2>
        <p className="small muted">Plan-change proration previews are on each institution&apos;s Subscription tab.</p>
        <DataTable<Inv & Record<string, unknown>> endpoint="/platform/billing/invoices" caption="SaaS invoices" exportName="saas-invoices" reloadKey={reload} rowKey={(r) => r.id} emptyTitle="No invoices issued yet"
          columns={[
            { key: "number", label: "Invoice" }, { key: "kind", label: "Kind" }, { key: "status", label: "Status", kind: "status" },
            { key: "total_minor", label: "Total", kind: "money" }, { key: "paid_minor", label: "Paid", kind: "money" }, { key: "credited_minor", label: "Credited", kind: "money" },
            { key: "due_at", label: "Due", kind: "date" },
            { key: "actions", label: "Actions", render: (r) => (
              <ReasonAction label="Credit note" title={`Issue a credit note against ${r.number}?`} onSubmit={async (reason) => { await post(`/platform/billing/invoices/${encodeURIComponent(r.number)}/credit-notes`, { amount_minor: Math.round(Number(amt) * 100), reason }); setReload((n) => n + 1); }}>
                <Field id={`cn-${r.id}`} label="Amount (₹)" required>{(a) => <input {...a} className="input" inputMode="decimal" value={amt} onChange={(e) => setAmt(e.target.value)} />}</Field>
              </ReasonAction>
            ) },
          ]} />
      </section>
    </>
  );
}
