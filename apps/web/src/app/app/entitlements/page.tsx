"use client";

import { useMemo, useState, type FormEvent } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState } from "@/design/states";
import { api } from "@/lib/api";
import { humanize } from "@/lib/format";
import { useSession } from "@/lib/session";

/** Institution view of its modules. Admins can request changes; only Manima can grant them (V4-04). */
function Entitlements() {
  const { caps } = useSession();
  const canRequest = !!caps?.permissions.includes("tenancy.entitlement.request");
  const [filter, setFilter] = useState("");
  const [req, setReq] = useState<{ key: string; name: string; mode: "on" | "off" } | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const groups = useMemo(() => {
    const out: Record<string, [string, NonNullable<typeof caps>["features"][string]][]> = {};
    for (const [k, f] of Object.entries(caps?.features ?? {})) {
      if (filter && !`${k} ${f.name}`.toLowerCase().includes(filter.toLowerCase())) continue;
      (out[f.domain] ??= []).push([k, f]);
    }
    return Object.entries(out).sort(([a], [b]) => a.localeCompare(b));
  }, [caps, filter]);

  async function submit() {
    if (!req) return;
    setErr(null);
    try {
      await api("/institution/entitlement-requests", { body: { feature_key: req.key, mode: req.mode, reason } });
      setMsg(`Request to turn ${req.mode} "${req.name}" sent to Manima for approval. Nothing changes until it is approved.`);
    } catch (x) { setErr(x); }
    setReq(null); setReason("");
  }
  return (
    <>
      <PageHead title="Modules & features" crumbs={[{ href: "/app", label: "Home" }, { label: "Settings" }, { label: "Modules & features" }]}>
        <p className="muted">Configuration version {caps?.config_version ?? "—"}. Availability is decided by Manima&apos;s Control Centre and enforced by the server.</p>
      </PageHead>
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status" className="badge badge-ok">{msg}</p>}
      <form className="filter-bar" onSubmit={(e: FormEvent) => e.preventDefault()}>
        <label htmlFor="ent-filter">Find a feature</label>
        <input id="ent-filter" className="input" style={{ width: 280 }} value={filter} onChange={(e) => setFilter(e.target.value)} />
      </form>
      {!groups.length ? <EmptyState title="No features match" /> : groups.map(([domain, list]) => (
        <section key={domain} className="card" aria-labelledby={`d-${domain}`}>
          <h2 id={`d-${domain}`} className="h3">{humanize(domain)}</h2>
          {list.map(([k, f]) => (
            <div className="toggle-row" key={k}>
              <div>
                <strong>{f.name}</strong> <code className="small muted">{k}</code><br />
                <StatusBadge status={f.state} /> <span className="small muted">{humanize(f.reason)}{f.provider_state ? ` · provider ${humanize(f.provider_state)}` : ""}</span>
              </div>
              {canRequest && f.state === "blocked_edition" && <span className="small muted">Not part of your edition</span>}
              {canRequest && f.state !== "blocked_edition" && (
                <button className="btn btn-ghost btn-sm" onClick={() => setReq({ key: k, name: f.name, mode: f.state === "enabled" ? "off" : "on" })}>
                  Request {f.state === "enabled" ? "removal" : "access"}
                </button>
              )}
            </div>
          ))}
        </section>
      ))}
      <ConfirmDialog open={!!req} title={`Request to turn ${req?.mode ?? ""} ${req?.name ?? ""}`} confirmLabel="Send request" onCancel={() => setReq(null)} onConfirm={submit}
        body="Manima reviews every request. Turning a module off keeps history read-only; it never deletes records.">
        <Field id="er_reason" label="Why do you need this change?" required hint="At least 5 characters">{(a) => <textarea {...a} className="textarea" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="entitlements"><Entitlements /></ModuleGate>;
}
