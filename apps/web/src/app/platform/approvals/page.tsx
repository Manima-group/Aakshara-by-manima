"use client";

import Link from "next/link";
import { useState } from "react";
import { PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { PCRUMB, ReasonAction, post } from "@/components/platform/common";
import { formatDateTime, humanize } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Change = { id: string; tenant_id: string; status: string; changes: { feature_key: string; mode: string; quota?: number | null }[]; sensitive: boolean; origin: string; reason: string | null; requested_by: string | null; created_at: string;
  tenant: string | null; scope: { level: string; campus_ids: string[] }; before_after: Record<string, { before: string; after: string }>;
  outstanding: Record<string, Record<string, number>>; newly_hidden_dependents: string[]; stale: boolean };

export default function ApprovalsPage() {
  const [status, setStatus] = useState("pending_approval");
  const list = useApi<Change[]>(`/platform/entitlement-changes?status=${status}`);
  return (
    <>
      <PageHead title="Entitlement approvals" crumbs={[PCRUMB, { label: "Approvals" }]}>
        <p className="muted">Sensitive entitlement changes need a second approver. You cannot approve your own request.</p>
      </PageHead>
      <div className="filter-bar">
        <label htmlFor="st">Status</label>
        <select id="st" className="input" value={status} onChange={(e) => setStatus(e.target.value)}>
          {["pending_approval", "committed", "previewed", "rejected"].map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
        </select>
      </div>
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="Nothing here">No entitlement changes with this status.</EmptyState> : (
        <div className="table-wrap" tabIndex={0}><table>
          <caption className="sr-only">Entitlement change requests</caption>
          <thead><tr><th scope="col">Requested</th><th scope="col">Institution</th><th scope="col">Changes</th><th scope="col">Reason</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{list.data.map((c) => (
            <tr key={c.id}>
              <td>{formatDateTime(c.created_at)}</td>
              <td><Link href={`/platform/tenants/${c.tenant_id}`}>{c.tenant ?? "Open institution"}</Link><div className="meta">{c.scope.level === "campus" ? `${c.scope.campus_ids.length} campus(es)` : "Whole institution"}</div></td>
              <td><ul className="small">{c.changes.map((x) => <li key={x.feature_key}><code>{x.feature_key}</code> → {humanize(x.mode)}{x.quota != null ? ` (quota ${x.quota})` : ""}</li>)}</ul>
                {Object.keys(c.before_after).length > 0 && <ul className="small meta">{Object.entries(c.before_after).map(([k, v]) => <li key={k}><code>{k}</code>: {humanize(v.before)} → {humanize(v.after)}</li>)}</ul>}
                {Object.keys(c.outstanding).length > 0 && <p className="next-step small">Open work left behind: {Object.entries(c.outstanding).map(([k, v]) => `${k} (${Object.entries(v).filter(([, n]) => n).map(([n, q]) => `${q} ${humanize(n).toLowerCase()}`).join(", ")})`).join("; ")}</p>}
                {c.newly_hidden_dependents.length > 0 && <p className="meta small">Also hidden: {c.newly_hidden_dependents.join(", ")}</p>}
                {c.stale && <p className="next-step small">The institution&apos;s settings changed since this preview; approving will be refused.</p>}
                {c.sensitive && <span className="badge badge-warn">Sensitive</span>}</td>
              <td>{c.reason ?? "—"}</td>
              <td><StatusBadge status={c.status} /></td>
              <td>{c.status === "pending_approval" && <ReasonAction requireReason={false} label="Approve" title="Approve this entitlement change?" onSubmit={async () => { await post(`/platform/entitlement-changes/${c.id}/approve`, {}); list.reload(); }}>
                <p>The change takes effect immediately and is recorded with you as second approver.</p></ReasonAction>}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </>
  );
}
