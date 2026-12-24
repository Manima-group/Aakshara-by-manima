"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Rule = { id: string; domain: string; keep_months: number | null; basis: string; status: string; proposed_by: string | null; approved_by: string | null; decided_at: string | null };
type Item = { domain: string; label: string; current: Rule | null; pending: Rule | null; effective: string };
type Matrix = { items: Item[]; deletion_enabled: boolean; can_propose: boolean; can_approve: boolean };
type Preview = { items: { domain: string; keep_months: number; older_than: string; records: Record<string, number> }[]; note: string };

function Retention() {
  const m = useApi<Matrix>("/institution/retention");
  const pv = useApi<Preview>("/institution/retention/preview");
  const [f, setF] = useState({ domain: "", keep_months: "", basis: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  function reload() { m.reload(); pv.reload(); }
  async function propose(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      await api("/institution/retention", { body: { domain: f.domain, keep_months: f.keep_months ? Number(f.keep_months) : null, basis: f.basis } });
      setMsg("Proposal sent. It takes effect only after the owner approves it."); setF({ domain: "", keep_months: "", basis: "" }); reload();
    } catch (x) { setErr(x); }
  }
  async function decide(r: Rule, approve: boolean) {
    setErr(null); setMsg("");
    try { await api(`/institution/retention/${r.id}/decide`, { body: { approve } }); setMsg(approve ? "Rule approved." : "Proposal rejected."); reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <PageHead title="Data retention" crumbs={[{ href: "/app", label: "Home" }, { label: "Data retention" }]}>
        <p className="muted">How long each kind of record is kept. Nothing has a built-in period: until your institution approves a rule, records are kept. Each rule needs a policy reference and the owner’s approval. This screen only shows what a rule would cover; deleting records is switched off until legal review.</p>
      </PageHead>
      {m.loading ? <LoadingState /> : m.error ? <ApiErrorView error={m.error} onRetry={m.reload} /> : (
        <div className="stack">
          {err ? <ApiErrorView error={err} /> : null}
          {msg && <p role="status">{msg}</p>}
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Retention by area</caption>
            <thead><tr><th scope="col">Area</th><th scope="col">Kept for</th><th scope="col">Policy reference</th><th scope="col">Waiting for approval</th></tr></thead>
            <tbody>{m.data!.items.map((i) => (
              <tr key={i.domain}>
                <td>{i.label}</td><td>{i.effective}</td><td>{i.current?.basis ?? <span className="meta">Not set</span>}</td>
                <td>{i.pending ? (
                  <div className="stack">
                    <span>{i.pending.keep_months ? `${i.pending.keep_months} months` : "Keep indefinitely"} <StatusBadge status="pending" /></span>
                    <span className="meta">{i.pending.basis}</span>
                    {m.data!.can_approve && (
                      <div className="btn-row">
                        <button type="button" className="btn btn-primary btn-sm" onClick={() => decide(i.pending!, true)}>Approve</button>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => decide(i.pending!, false)}>Reject</button>
                      </div>)}
                  </div>) : "—"}</td>
              </tr>))}
            </tbody></table></div>
          {m.data!.can_propose && (
            <form onSubmit={propose} className="stack">
              <h2 className="h3">Propose a rule</h2>
              <div className="form-grid">
                <Field id="rt-domain" label="Area" required>{(a) => (
                  <select {...a} className="select" value={f.domain} onChange={(e) => setF({ ...f, domain: e.target.value })}>
                    <option value="">Choose…</option>{m.data!.items.map((i) => <option key={i.domain} value={i.domain}>{i.label}</option>)}
                  </select>)}</Field>
                <Field id="rt-months" label="Keep for (months)" hint="Leave blank to keep indefinitely">{(a) => <input {...a} className="input" type="number" min={1} max={1200} value={f.keep_months} onChange={(e) => setF({ ...f, keep_months: e.target.value })} />}</Field>
              </div>
              <Field id="rt-basis" label="Policy or legal reference" required hint="At least 10 characters">{(a) => <textarea {...a} className="textarea" maxLength={1000} value={f.basis} onChange={(e) => setF({ ...f, basis: e.target.value })} />}</Field>
              <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={!f.domain || f.basis.trim().length < 10}>Send for approval</button></div>
            </form>
          )}
          <h2 className="h3">Records older than an approved rule</h2>
          {pv.loading ? <LoadingState /> : pv.error ? <ApiErrorView error={pv.error} onRetry={pv.reload} /> : !pv.data!.items.length ? <p className="meta">No approved rule with a time limit yet.</p> : (
            <ul className="item-list">{pv.data!.items.map((i) => (
              <li key={i.domain}><strong>{m.data!.items.find((x) => x.domain === i.domain)?.label ?? i.domain}</strong> <span className="meta">older than {formatDateTime(`${i.older_than}T00:00:00`)}:</span> {Object.entries(i.records).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", ")}</li>))}
            </ul>
          )}
          <p className="meta">{pv.data?.note}</p>
        </div>
      )}
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="retention"><Retention /></ModuleGate>;
}
