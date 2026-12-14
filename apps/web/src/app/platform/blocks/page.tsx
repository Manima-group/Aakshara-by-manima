"use client";

import { useState } from "react";
import { Field, PageHead } from "@/design/components";
import { ApiErrorView, LoadingState } from "@/design/states";
import { PCRUMB, ReasonAction, post } from "@/components/platform/common";
import { useApi } from "@/lib/useApi";

type Feature = { key: string; name: string; domain: string; core: boolean };

/** Emergency kill-switch per feature across all tenants (V4-04). Always reason-gated and audited. */
export default function BlocksPage() {
  const feats = useApi<Feature[]>("/platform/features");
  const [key, setKey] = useState("");
  const [q, setQ] = useState("");
  const opts = (feats.data ?? []).filter((f) => !f.core && (!q || `${f.key} ${f.name}`.toLowerCase().includes(q.toLowerCase())));
  return (
    <>
      <PageHead title="Emergency blocks" crumbs={[PCRUMB, { label: "Emergency blocks" }]}>
        <p className="muted">Block a feature for every institution at once, for example during a provider incident. Core features cannot be blocked.</p>
      </PageHead>
      <div className="card stack">
        {feats.loading ? <LoadingState /> : feats.error ? <ApiErrorView error={feats.error} onRetry={feats.reload} /> : (
          <>
            <Field id="fq" label="Filter features">{(a) => <input {...a} className="input" value={q} onChange={(e) => setQ(e.target.value)} />}</Field>
            <Field id="fk" label="Feature">{(a) => <select {...a} className="input" value={key} onChange={(e) => setKey(e.target.value)}>
              <option value="">Choose a feature…</option>{opts.map((f) => <option key={f.key} value={f.key}>{f.name} ({f.key})</option>)}</select>}</Field>
            {key && (
              <div className="btn-row">
                <ReasonAction danger label="Block feature" title={`Block ${key} for all institutions?`} onSubmit={(reason) => post("/platform/emergency-blocks", { feature_key: key, reason, active: true })}>
                  <p>Users will see the feature as unavailable until the block is lifted.</p>
                </ReasonAction>
                <ReasonAction label="Lift block" title={`Lift the emergency block on ${key}?`} onSubmit={(reason) => post("/platform/emergency-blocks", { feature_key: key, reason, active: false })} />
              </div>
            )}
          </>
        )}
      </div>
    </>
  );
}
