"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, MoneyText, PageHead } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Budget = { id: string; fiscal_year: string; head: string; amount_minor: number; approval_limit_minor: number | null; committed_minor: number; available_minor: number };
const toMinor = (v: string) => Math.round(Number(v || "0") * 100);

function Budgets() {
  const { caps } = useSession();
  const admin = !!caps?.permissions.includes("finance.budget.administer");
  const list = useApi<{ items: Budget[] }>("/finance/budgets");
  const [f, setF] = useState({ fiscal_year: "2026-27", head: "", amount: "", limit: "" });
  const [err, setErr] = useState<unknown>(null);
  async function save(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      await api("/finance/budgets", { body: { fiscal_year: f.fiscal_year, head: f.head, amount_minor: toMinor(f.amount), approval_limit_minor: f.limit ? toMinor(f.limit) : null } });
      setF({ ...f, head: "", amount: "", limit: "" }); list.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <>
      <PageHead title="Budgets" crumbs={[{ href: "/app", label: "Home" }, { label: "Budgets" }]}>
        <p className="muted">Spending budgets per head and year. A purchase request that would go over its budget, or over the per-request limit, needs finance approval as a budget exception. Committed spend counts approved and ordered requests.</p>
      </PageHead>
      <div className="grid-2">
        <section className="card stack" aria-labelledby="bg-h">
          <h2 id="bg-h" className="h3">Budgets</h2>
          {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.items.length ? <EmptyState title="No budgets yet" /> : (
            <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Budgets</caption>
              <thead><tr><th scope="col">Year</th><th scope="col">Head</th><th scope="col" className="num">Budget</th><th scope="col" className="num">Committed</th><th scope="col" className="num">Available</th><th scope="col" className="num">Per-request limit</th></tr></thead>
              <tbody>{list.data.items.map((b) => (
                <tr key={b.id} className={b.available_minor < 0 ? "row-warn" : undefined}><td>{b.fiscal_year}</td><td>{b.head}</td>
                  <td className="num"><MoneyText minor={b.amount_minor} /></td><td className="num"><MoneyText minor={b.committed_minor} /></td>
                  <td className="num"><MoneyText minor={b.available_minor} /></td><td className="num">{b.approval_limit_minor != null ? <MoneyText minor={b.approval_limit_minor} /> : "—"}</td></tr>))}
              </tbody></table></div>
          )}
        </section>
        {admin && (
          <form className="card stack" onSubmit={save} aria-labelledby="bn-h">
            <h2 id="bn-h" className="h3">Add a budget</h2>
            <div className="form-grid">
              <Field id="bn-y" label="Financial year" required hint="For example 2026-27">{(a) => <input {...a} className="input" value={f.fiscal_year} onChange={(e) => setF({ ...f, fiscal_year: e.target.value })} />}</Field>
              <Field id="bn-h2" label="Head" required>{(a) => <input {...a} className="input" value={f.head} onChange={(e) => setF({ ...f, head: e.target.value })} placeholder="Lab supplies" />}</Field>
              <Field id="bn-a" label="Budget (₹)" required>{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} />}</Field>
              <Field id="bn-l" label="Per-request limit (₹)">{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={f.limit} onChange={(e) => setF({ ...f, limit: e.target.value })} />}</Field>
            </div>
            {err ? <ApiErrorView error={err} /> : null}
            <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={f.head.trim().length < 2 || !f.amount}>Save budget</button></div>
          </form>
        )}
      </div>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="budgets"><Budgets /></ModuleGate>;
}
