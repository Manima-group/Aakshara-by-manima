"use client";

import { useState, type FormEvent } from "react";
import { Field, MoneyText, PageHead, StatusBadge, ErrorSummary } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { PCRUMB, post, type Plan } from "@/components/platform/common";
import { humanize } from "@/lib/format";
import { useApi, fieldErrors } from "@/lib/useApi";

export default function PlansPage() {
  const plans = useApi<Plan[]>("/platform/plans");
  const [f, setF] = useState({ plan_code: "", name: "", edition: "both", price_minor: "", billing_unit: "flat", period: "annual" });
  const [errs, setErrs] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    const v: Record<string, string> = {};
    if (!/^[a-z0-9_-]{2,40}$/.test(f.plan_code)) v.plan_code = "Use 2–40 lowercase letters, digits, - or _";
    if (f.name.trim().length < 2) v.name = "Enter a plan name";
    const rupees = Number(f.price_minor);
    if (!Number.isFinite(rupees) || rupees < 0) v.price_minor = "Enter a price in rupees";
    setErrs(v); if (Object.keys(v).length) return;
    setErr(null);
    try {
      await post("/platform/plans/versions", { ...f, price_minor: Math.round(rupees * 100) });
      setMsg(`New version of ${f.plan_code} published.`); plans.reload();
    } catch (x) { const fe = fieldErrors(x); if (Object.keys(fe).length) setErrs(fe); else setErr(x); }
  }
  return (
    <>
      <PageHead title="Plans & versions" crumbs={[PCRUMB, { label: "Plans" }]}>
        <p className="muted">Plan versions are immutable once active; changes create a new version. Existing subscriptions keep their version.</p>
      </PageHead>
      {plans.loading ? <LoadingState /> : plans.error ? <ApiErrorView error={plans.error} onRetry={plans.reload} /> : !plans.data?.length ? <EmptyState title="No plans" /> : (
        <div className="stack">
          {plans.data.map((p) => (
            <section key={p.id} className="card" aria-labelledby={`p-${p.id}`}>
              <h2 id={`p-${p.id}`} className="h3">{p.name} <span className="badge badge-muted">{p.code}</span> <span className="badge badge-info">{humanize(p.edition)}</span></h2>
              <div className="table-wrap" tabIndex={0}><table><caption className="sr-only">Versions of {p.name}</caption>
                <thead><tr><th scope="col">Version</th><th scope="col">Status</th><th scope="col" className="num">Price</th><th scope="col">Unit</th><th scope="col">Period</th><th scope="col" className="num">Features</th></tr></thead>
                <tbody>{p.versions.map((v) => (
                  <tr key={v.id}><td>v{v.version_no}</td><td><StatusBadge status={v.status} /></td><td className="num"><MoneyText minor={v.price_minor} currency={v.currency} /></td>
                    <td>{humanize(v.billing_unit)}</td><td>{humanize(v.period)}</td>
                    <td className="num"><details><summary>{v.features.length}</summary><p className="small">{v.features.join(", ")}</p></details></td></tr>
                ))}</tbody></table></div>
            </section>
          ))}
        </div>
      )}
      <form className="card" style={{ marginTop: 24 }} onSubmit={submit} noValidate aria-labelledby="nv-h">
        <h2 id="nv-h" className="h3">Publish a plan version</h2>
        <ErrorSummary errors={errs} />
        <div className="form-grid">
          <Field id="plan_code" label="Plan code" required error={errs.plan_code}>{(a) => <input {...a} className="input" value={f.plan_code} onChange={(e) => setF({ ...f, plan_code: e.target.value })} />}</Field>
          <Field id="name" label="Name" required error={errs.name}>{(a) => <input {...a} className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
          <Field id="edition" label="Edition">{(a) => <select {...a} className="input" value={f.edition} onChange={(e) => setF({ ...f, edition: e.target.value })}>{["both", "school", "college"].map((x) => <option key={x} value={x}>{humanize(x)}</option>)}</select>}</Field>
          <Field id="price_minor" label="Price (₹)" required error={errs.price_minor}>{(a) => <input {...a} className="input" inputMode="decimal" value={f.price_minor} onChange={(e) => setF({ ...f, price_minor: e.target.value })} />}</Field>
          <Field id="billing_unit" label="Billing unit">{(a) => <select {...a} className="input" value={f.billing_unit} onChange={(e) => setF({ ...f, billing_unit: e.target.value })}>{["flat", "per_student", "per_campus"].map((x) => <option key={x} value={x}>{humanize(x)}</option>)}</select>}</Field>
          <Field id="period" label="Period">{(a) => <select {...a} className="input" value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })}>{["monthly", "annual"].map((x) => <option key={x} value={x}>{humanize(x)}</option>)}</select>}</Field>
        </div>
        <button type="submit" className="btn btn-primary">Publish version</button>
        {msg && <p role="status" className="badge badge-ok">{msg}</p>}
        {err ? <ApiErrorView error={err} /> : null}
      </form>
    </>
  );
}
