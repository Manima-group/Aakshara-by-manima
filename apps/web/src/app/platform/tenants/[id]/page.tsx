"use client";

import { Fragment, use, useState } from "react";
import { MoneyText, PageHead, StatusBadge, Tabs, Field } from "@/design/components";
import { DataTable } from "@/design/DataTable";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { EntitlementEditor } from "@/components/platform/EntitlementEditor";
import { PCRUMB, ReasonAction, post, type Plan } from "@/components/platform/common";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Detail = {
  id: string; slug: string; name: string; edition: string; lifecycle: string; is_demo: boolean; config_version: number;
  campuses: { id: string; code: string; name: string; status: string }[];
  usage: { unit: string; used: number; reserved: number }[];
  provider_readiness: { provider: string; adapter: string; state: string }[];
  subscription: { id: string; status: string; plan_version_id: string; period_end: string; trial_ends_at: string | null } | null;
};

const TABS = ["overview", "campuses", "subscription", "entitlements", "usage", "billing", "providers", "audit"].map((id) => ({ id, label: id === "providers" ? "Provider readiness" : humanize(id) }));
const LIFECYCLES = ["trial", "active", "grace", "suspended", "cancelled", "archived"];

function Subscription({ t }: { t: Detail }) {
  const plans = useApi<Plan[]>("/platform/plans");
  const [pv, setPv] = useState("");
  const [preview, setPreview] = useState<Record<string, unknown> | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const versions = (plans.data ?? []).flatMap((p) => p.versions.filter((v) => v.status === "active").map((v) => ({ ...v, plan: p.name })));
  const current = versions.find((v) => v.id === t.subscription?.plan_version_id);
  async function doPreview() {
    setErr(null); setMsg("");
    try { const r = await post(`/platform/tenants/${t.id}/subscription/plan-change`, { plan_version_id: pv }) as { preview: Record<string, unknown> }; setPreview(r.preview); } catch (e) { setErr(e); }
  }
  async function confirm() {
    try {
      await post(`/platform/tenants/${t.id}/subscription/plan-change`, { plan_version_id: pv, confirm_net_minor: Number(preview?.net_minor ?? 0) });
      setMsg("Plan changed."); setPreview(null);
    } catch (e) { setErr(e); }
  }
  if (!t.subscription) return <EmptyState title="No subscription">This institution has no subscription record.</EmptyState>;
  return (
    <div className="stack">
      <dl className="dl">
        <dt>Status</dt><dd><StatusBadge status={t.subscription.status} /></dd>
        <dt>Plan</dt><dd>{current ? `${current.plan} v${current.version_no}` : t.subscription.plan_version_id}</dd>
        <dt>Period ends</dt><dd>{formatDateTime(t.subscription.period_end)}</dd>
        <dt>Trial ends</dt><dd>{t.subscription.trial_ends_at ? formatDateTime(t.subscription.trial_ends_at) : "—"}</dd>
      </dl>
      <h3 className="h3">Change plan</h3>
      <p className="small muted">A proration preview is shown first; the change is committed only after you confirm the net amount.</p>
      <Field id="pv" label="New plan version">
        {(a) => <select {...a} className="input" value={pv} onChange={(e) => { setPv(e.target.value); setPreview(null); }}>
          <option value="">Choose…</option>
          {versions.map((v) => <option key={v.id} value={v.id}>{v.plan} v{v.version_no} · {humanize(v.billing_unit)} · {humanize(v.period)}</option>)}
        </select>}
      </Field>
      <div className="btn-row"><button type="button" className="btn btn-secondary" disabled={!pv} onClick={doPreview}>Preview proration</button></div>
      {preview && (
        <div className="card" aria-live="polite">
          <h4>Proration preview</h4>
          <dl className="dl">{Object.entries(preview).map(([k, v]) => <Fragment key={k}><dt>{humanize(k)}</dt><dd>{k.endsWith("_minor") ? <MoneyText minor={Number(v)} /> : String(v)}</dd></Fragment>)}</dl>
          <button type="button" className="btn btn-primary" onClick={confirm}>Confirm plan change</button>
        </div>
      )}
      {msg && <p role="status" className="badge badge-ok">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
    </div>
  );
}

function Providers({ t, reload }: { t: Detail; reload: () => void }) {
  const [edit, setEdit] = useState<{ provider: string; adapter: string; state: string; secret_ref: string } | null>(null);
  const [err, setErr] = useState<unknown>(null);
  return (
    <div className="stack">
      <div className="table-wrap" tabIndex={0}><table>
        <caption className="sr-only">Provider readiness</caption>
        <thead><tr><th scope="col">Provider</th><th scope="col">Adapter</th><th scope="col">State</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{t.provider_readiness.map((p) => (
          <tr key={p.provider}><td>{humanize(p.provider)}</td><td>{p.adapter}</td><td><StatusBadge status={p.state} /></td>
            <td><button type="button" className="btn btn-ghost btn-sm" onClick={() => setEdit({ ...p, secret_ref: "" })}>Edit<span className="sr-only"> {p.provider}</span></button></td></tr>
        ))}</tbody>
      </table></div>
      {edit && (
        <form className="card" onSubmit={async (e) => {
          e.preventDefault(); setErr(null);
          try { await api(`/platform/tenants/${t.id}/provider-readiness`, { method: "PUT", body: { provider: edit.provider, adapter: edit.adapter, state: edit.state, secret_ref: edit.secret_ref || null } }); setEdit(null); reload(); } catch (x) { setErr(x); }
        }}>
          <h3 className="h3">Readiness: {humanize(edit.provider)}</h3>
          <p className="small muted">Store only a secret reference (vault path), never the secret itself.</p>
          <div className="form-grid">
            <Field id="pr-adapter" label="Adapter">{(a) => <input {...a} className="input" value={edit.adapter} onChange={(e) => setEdit({ ...edit, adapter: e.target.value })} />}</Field>
            <Field id="pr-state" label="State">{(a) => <select {...a} className="input" value={edit.state} onChange={(e) => setEdit({ ...edit, state: e.target.value })}>
              {["not_configured", "sandbox", "live", "degraded"].map((s) => <option key={s} value={s}>{humanize(s)}</option>)}</select>}</Field>
            <Field id="pr-secret" label="Secret reference" hint="e.g. vault://tenants/slug/payments">{(a) => <input {...a} className="input" value={edit.secret_ref} onChange={(e) => setEdit({ ...edit, secret_ref: e.target.value })} />}</Field>
          </div>
          <div className="btn-row"><button className="btn btn-primary" type="submit">Save readiness</button><button type="button" className="btn btn-ghost" onClick={() => setEdit(null)}>Cancel</button></div>
          {err ? <ApiErrorView error={err} /> : null}
        </form>
      )}
    </div>
  );
}

export default function TenantDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const d = useApi<Detail>(`/platform/tenants/${id}`);
  const [tab, setTab] = useState("overview");
  const [lc, setLc] = useState("");
  if (d.loading && !d.data) return <LoadingState />;
  if (d.error) return <ApiErrorView error={d.error} onRetry={d.reload} />;
  const t = d.data;
  if (!t) return null;
  return (
    <>
      <PageHead title={t.name} crumbs={[PCRUMB, { href: "/platform/tenants", label: "Institutions" }, { label: t.name }]}>
        <p className="muted">{t.slug} · {humanize(t.edition)} edition · <StatusBadge status={t.lifecycle} /> {t.is_demo && <span className="badge badge-warn">Demo (synthetic data)</span>}</p>
      </PageHead>
      <Tabs tabs={TABS} active={tab} onChange={setTab} label="Institution sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card" tabIndex={0}>
        {tab === "overview" && (
          <div className="stack">
            <dl className="dl">
              <dt>Config version</dt><dd>{t.config_version}</dd>
              <dt>Campuses</dt><dd>{t.campuses.length}</dd>
              <dt>Subscription</dt><dd>{t.subscription ? <StatusBadge status={t.subscription.status} /> : "—"}</dd>
            </dl>
            <h3 className="h3">Lifecycle</h3>
            <Field id="lc" label="Move to lifecycle state">{(a) => <select {...a} className="input" value={lc} onChange={(e) => setLc(e.target.value)}>
              <option value="">Choose…</option>{LIFECYCLES.filter((x) => x !== t.lifecycle).map((x) => <option key={x} value={x}>{humanize(x)}</option>)}</select>}</Field>
            {lc && <ReasonAction label={`Set ${humanize(lc)}`} title={`Change lifecycle to ${humanize(lc)}?`} danger={["suspended", "cancelled", "archived"].includes(lc)}
              onSubmit={async (reason) => { await post(`/platform/tenants/${t.id}/lifecycle`, { lifecycle: lc, reason }); setLc(""); d.reload(); }}>
              <p>Suspension and cancellation affect every user of this institution.</p>
            </ReasonAction>}
          </div>
        )}
        {tab === "campuses" && (t.campuses.length ? (
          <div className="table-wrap" tabIndex={0}><table><caption className="sr-only">Campuses</caption>
            <thead><tr><th scope="col">Code</th><th scope="col">Name</th><th scope="col">Status</th></tr></thead>
            <tbody>{t.campuses.map((c) => <tr key={c.id}><td>{c.code}</td><td>{c.name}</td><td><StatusBadge status={c.status} /></td></tr>)}</tbody></table></div>
        ) : <EmptyState title="No campuses" />)}
        {tab === "subscription" && <Subscription t={t} />}
        {tab === "entitlements" && <EntitlementEditor tenantId={t.id} edition={t.edition} />}
        {tab === "usage" && (t.usage.length ? (
          <div className="table-wrap" tabIndex={0}><table><caption className="sr-only">Usage counters</caption>
            <thead><tr><th scope="col">Unit</th><th scope="col" className="num">Used</th><th scope="col" className="num">Reserved</th></tr></thead>
            <tbody>{t.usage.map((u) => <tr key={u.unit}><td>{humanize(u.unit)}</td><td className="num">{u.used}</td><td className="num">{u.reserved}</td></tr>)}</tbody></table></div>
        ) : <EmptyState title="No usage recorded yet">Usage counters appear once metered features are used.</EmptyState>)}
        {tab === "billing" && (
          <div className="stack">
            <ReasonAction requireReason={false} label="Issue invoice" title="Issue a SaaS invoice for the current period?" onSubmit={() => post(`/platform/tenants/${t.id}/invoices`, {})} />
            <DataTable endpoint="/platform/billing/invoices" query={{ tenant_id: t.id }} caption="SaaS invoices for this institution" exportName={`invoices-${t.slug}`} emptyTitle="No invoices yet"
              columns={[{ key: "number", label: "Invoice" }, { key: "kind", label: "Kind" }, { key: "status", label: "Status", kind: "status" }, { key: "total_minor", label: "Total", kind: "money" }, { key: "paid_minor", label: "Paid", kind: "money" }, { key: "due_at", label: "Due", kind: "date" }]} />
          </div>
        )}
        {tab === "providers" && <Providers t={t} reload={d.reload} />}
        {tab === "audit" && (
          <DataTable endpoint="/platform/audit-events" query={{ tenant_id: t.id, limit: "200" }} caption="Audit events for this institution" exportName={`audit-${t.slug}`}
            columns={[{ key: "at", label: "When", kind: "date" }, { key: "actor", label: "Actor" }, { key: "action", label: "Action" }, { key: "outcome", label: "Outcome", kind: "status" }, { key: "reason", label: "Reason" }]} />
        )}
      </div>
    </>
  );
}
