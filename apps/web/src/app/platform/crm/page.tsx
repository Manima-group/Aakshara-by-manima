"use client";

import { useState } from "react";
import { Field, PageHead } from "@/design/components";
import { DataTable } from "@/design/DataTable";
import { PCRUMB, ReasonAction, post } from "@/components/platform/common";
import { humanize } from "@/lib/format";

type Lead = { id: string; institution_name: string; type: string; stage: string; source: string; city: string | null; verified: boolean; created_at: string };
const STAGES = ["new", "contacted", "demo", "quotation", "proposal", "won", "lost"];

function StageChange({ lead, onDone }: { lead: Lead; onDone: () => void }) {
  const [stage, setStage] = useState(lead.stage);
  return (
    <ReasonAction requireReason={false} label="Move stage" title={`Move ${lead.institution_name}`} onSubmit={async () => {
      const note = (document.getElementById(`note-${lead.id}`) as HTMLTextAreaElement | null)?.value || null;
      await post(`/platform/crm/leads/${lead.id}/stage`, { stage, note, lost_reason: stage === "lost" ? note : null }); onDone();
    }}>
      <Field id={`stage-${lead.id}`} label="Stage">{(a) => <select {...a} className="input" value={stage} onChange={(e) => setStage(e.target.value)}>{STAGES.map((s) => <option key={s} value={s}>{humanize(s)}</option>)}</select>}</Field>
      <Field id={`note-${lead.id}`} label={stage === "lost" ? "Lost reason" : "Note"} required={stage === "lost"}>{(a) => <textarea {...a} className="textarea" />}</Field>
    </ReasonAction>
  );
}

export default function CrmPage() {
  const [reload, setReload] = useState(0);
  return (
    <>
      <PageHead title="Sales CRM" crumbs={[PCRUMB, { label: "CRM" }]}>
        <p className="muted">Demo enquiries from the public site land here. Resellers see only their own leads.</p>
      </PageHead>
      <DataTable<Lead & Record<string, unknown>> endpoint="/platform/crm/leads" caption="Leads" exportName="crm-leads" reloadKey={reload} rowKey={(r) => r.id} emptyTitle="No leads yet" searchable
        columns={[
          { key: "institution_name", label: "Institution" }, { key: "type", label: "Type", render: (r) => humanize(r.type) }, { key: "city", label: "City" },
          { key: "stage", label: "Stage", kind: "status" }, { key: "source", label: "Source" },
          { key: "verified", label: "Verified", render: (r) => (r.verified ? "Yes" : "No") }, { key: "created_at", label: "Received", kind: "date" },
          { key: "actions", label: "Actions", render: (r) => <StageChange lead={r} onDone={() => setReload((n) => n + 1)} /> },
        ]} />
    </>
  );
}
