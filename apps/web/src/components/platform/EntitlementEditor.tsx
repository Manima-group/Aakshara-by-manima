"use client";

import { useMemo, useState } from "react";
import { Field, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Row = {
  key: string; name: string; domain: string; edition: string; core: boolean; plan_grant: boolean; override: string | null;
  state: string; reason: string; depends: string[]; quota: number | null; provider_state: string | null; scheduled: unknown;
};
type Ents = { tenant_id: string; config_version: number; features: Row[] };
type Mode = "inherit" | "on" | "off";
type Preview = { preview_id: string; impacts: unknown; sensitive: boolean; requires_second_approval: boolean };
type History = { version: number; reason: string | null; actor: string | null; at: string; diff: Record<string, [unknown, unknown]> };

/**
 * Control Centre entitlement toggles (V4-04): edit → preview impacts → reason → commit.
 * Sensitive changes go to pending approval for a second approver. The server is the source of truth.
 */
export function EntitlementEditor({ tenantId, edition }: { tenantId: string; edition: string }) {
  const ents = useApi<Ents>(`/platform/tenants/${tenantId}/entitlements`);
  const hist = useApi<History[]>(`/platform/tenants/${tenantId}/entitlement-history`);
  const [changes, setChanges] = useState<Record<string, Mode>>({});
  const [filter, setFilter] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [result, setResult] = useState<string>("");

  const groups = useMemo(() => {
    const out: Record<string, Row[]> = {};
    for (const r of ents.data?.features ?? []) {
      if (r.edition !== "both" && r.edition !== edition) continue;
      if (filter && !`${r.key} ${r.name}`.toLowerCase().includes(filter.toLowerCase())) continue;
      (out[r.domain] ??= []).push(r);
    }
    return Object.entries(out).sort(([a], [b]) => a.localeCompare(b));
  }, [ents.data, filter, edition]);

  if (ents.loading && !ents.data) return <LoadingState />;
  if (ents.error) return <ApiErrorView error={ents.error} onRetry={ents.reload} />;
  const data = ents.data!;
  const current = (r: Row): Mode => (r.override === "on" || r.override === "off" ? r.override : "inherit");
  const pending = Object.entries(changes).filter(([k, m]) => current(data.features.find((f) => f.key === k)!) !== m);

  async function doPreview() {
    setBusy(true); setErr(null); setResult("");
    try {
      const p = await api<Preview>(`/platform/tenants/${tenantId}/entitlement-changes/preview`, {
        body: { changes: pending.map(([feature_key, mode]) => ({ feature_key, mode })), expected_version: data.config_version },
      });
      setPreview(p);
    } catch (x) { setErr(x); }
    setBusy(false);
  }
  async function commit() {
    if (!preview) return;
    setBusy(true); setErr(null);
    try {
      const r = await api<{ change_id: string; status: string; config_version: number | null }>(`/platform/tenants/${tenantId}/entitlement-changes`, { body: { preview_id: preview.preview_id, reason } });
      setResult(r.status === "pending_approval"
        ? "Sensitive change submitted. A second Control Centre approver must approve it before it takes effect."
        : `Change applied. Configuration version is now ${r.config_version}.`);
      setPreview(null); setChanges({}); setReason("");
      ents.reload(); hist.reload();
    } catch (x) { setErr(x); }
    setBusy(false);
  }

  return (
    <div className="stack">
      <p className="muted">Configuration version <strong>{data.config_version}</strong>. Overrides win over the plan; dependencies and history protection are enforced by the server.</p>
      {err ? ((err as { code?: string }).code === "stale_version"
        ? <div className="error-summary" role="alert">Another change landed first. <button className="btn btn-ghost btn-sm" onClick={() => { setPreview(null); ents.reload(); }}>Reload entitlements</button></div>
        : <ApiErrorView error={err} />) : null}
      {result && <p role="status" className="badge badge-ok">{result}</p>}

      {!preview ? (
        <>
          <div className="filter-bar">
            <label htmlFor="ef">Filter features</label>
            <input id="ef" className="input" style={{ width: 260 }} value={filter} onChange={(e) => setFilter(e.target.value)} />
          </div>
          {!groups.length && <EmptyState title="No features match" />}
          {groups.map(([domain, rows]) => (
            <section key={domain} aria-labelledby={`ed-${domain}`}>
              <h3 id={`ed-${domain}`} className="h3">{humanize(domain)}</h3>
              {rows.map((r) => {
                const mode = changes[r.key] ?? current(r);
                return (
                  <div className="toggle-row" key={r.key} data-feature={r.key}>
                    <div>
                      <strong>{r.name}</strong> <code className="small muted">{r.key}</code>{r.core && <span className="badge badge-info">Core</span>}<br />
                      <StatusBadge status={r.state} /> <span className="small muted">{humanize(r.reason)} · plan {r.plan_grant ? "includes" : "excludes"}
                        {r.depends.length ? ` · needs ${r.depends.join(", ")}` : ""}{r.provider_state ? ` · provider ${humanize(r.provider_state)}` : ""}{r.quota != null ? ` · quota ${r.quota}` : ""}</span>
                    </div>
                    <div className="pill-group" role="group" aria-label={`${r.name} override`}>
                      {(["inherit", "on", "off"] as Mode[]).map((m) => (
                        <button key={m} type="button" aria-pressed={mode === m} disabled={r.core && m === "off"}
                          onClick={() => setChanges((c) => ({ ...c, [r.key]: m }))}>{m === "inherit" ? "Plan" : m === "on" ? "On" : "Off"}</button>
                      ))}
                    </div>
                  </div>
                );
              })}
            </section>
          ))}
          <div className="btn-row" style={{ position: "sticky", bottom: 0, background: "var(--white)", padding: "12px 0", borderTop: "1px solid var(--line)" }}>
            <span aria-live="polite">{pending.length} change{pending.length === 1 ? "" : "s"} staged</span>
            <button className="btn btn-primary" disabled={!pending.length || busy} onClick={doPreview}>Preview impact</button>
            {pending.length > 0 && <button className="btn btn-ghost" onClick={() => setChanges({})}>Discard</button>}
          </div>
        </>
      ) : (
        <section className="card" aria-labelledby="pv-h">
          <h3 id="pv-h" className="h3">Preview</h3>
          <ul>
            {pending.map(([k, m]) => <li key={k}><code>{k}</code> → <span className={m === "off" ? "diff-off" : "diff-on"}>{m === "inherit" ? "follow plan" : m}</span></li>)}
          </ul>
          <h4>Impacts reported by the server</h4>
          <pre className="small" style={{ whiteSpace: "pre-wrap", background: "var(--tint)", padding: 12, borderRadius: 8 }}>{JSON.stringify(preview.impacts, null, 2)}</pre>
          {preview.requires_second_approval && <p className="badge badge-warn">Sensitive change: a second approver is required before it takes effect.</p>}
          <Field id="ent_reason" label="Reason for this change" required hint="At least 5 characters; recorded in the tenant's entitlement history and audit log">
            {(a) => <textarea {...a} className="textarea" value={reason} onChange={(e) => setReason(e.target.value)} />}
          </Field>
          <div className="btn-row">
            <button className="btn btn-primary" disabled={reason.trim().length < 5 || busy} onClick={commit}>{preview.requires_second_approval ? "Submit for approval" : "Commit change"}</button>
            <button className="btn btn-ghost" onClick={() => setPreview(null)}>Back to edit</button>
          </div>
        </section>
      )}

      <section aria-labelledby="eh-h">
        <h3 id="eh-h" className="h3">Entitlement history</h3>
        {hist.loading ? <LoadingState /> : hist.error ? <ApiErrorView error={hist.error} /> : !hist.data?.length ? <EmptyState title="No changes recorded" /> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Entitlement history</caption>
            <thead><tr><th scope="col">Version</th><th scope="col">When</th><th scope="col">Reason</th><th scope="col">Changes</th></tr></thead>
            <tbody>{hist.data.map((h) => <tr key={h.version}><td>{h.version}</td><td>{formatDateTime(h.at)}</td><td>{h.reason ?? "—"}</td>
              <td className="small">{Object.entries(h.diff).map(([k, [a, b]]) => <div key={k}><code>{k}</code>: {JSON.stringify(a)} → {JSON.stringify(b)}</div>)}</td></tr>)}</tbody>
          </table></div>
        )}
      </section>
    </div>
  );
}
