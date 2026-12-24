"use client";

import { useState } from "react";
import { CsvImport } from "@/components/app/CsvImport";
import { ModuleGate } from "@/components/app/ModuleGate";
import { MoneyText, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Batch = { id: string; number: string; status: string; note: string | null; row_count: number; student_count: number; total_minor: number; invoice_count: number; staged_by: string | null; staged_at: string; posted_at: string | null };

function Imports() {
  const { me, caps } = useSession();
  const on = (f: string) => caps?.features?.[f]?.state === "enabled";
  const can = (p: string) => !!caps?.permissions.includes(p);
  const tabs = [
    ...(on("people.hr") && can("people.employee.create") ? [{ id: "staff", label: "Staff" }] : []),
    ...(on("finance.fees") && (can("finance.invoice.create") || can("finance.invoice.approve")) ? [{ id: "fees", label: "Fee dues" }] : []),
  ];
  const [tab, setTab] = useState(tabs[0]?.id ?? "staff");
  return (
    <>
      <PageHead title="Data imports" crumbs={[{ href: "/app", label: "Home" }, { label: "Data imports" }]}>
        <p className="muted">Bring in records from a spreadsheet. Every file is checked first, and nothing is saved unless every row is correct. Marks are imported from each exam’s marks entry page; students from the Migration Centre.</p>
      </PageHead>
      {!tabs.length ? <EmptyState title="Nothing to import">You do not have permission to import staff or fee dues.</EmptyState> : (
        <>
          {tabs.length > 1 && <Tabs tabs={tabs} active={tab} onChange={setTab} label="Import type" />}
          <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} style={{ paddingTop: 12 }}>
            {tab === "staff" && <StaffImport />}
            {tab === "fees" && <FeeImport me={me?.user.id ?? ""} canStage={can("finance.invoice.create")} canPost={can("finance.invoice.approve")} />}
          </div>
        </>
      )}
    </>
  );
}

function StaffImport() {
  return (
    <section className="card" aria-labelledby="si-h">
      <h2 id="si-h" className="h3">Import staff</h2>
      <p className="meta">Required: employee_no, full_name, join_date. Optional: department, designation and campus (code or name), annual_leave_days, bank_account_last4. Staff numbers that already exist are skipped, so you can run the same file again.</p>
      <CsvImport id="si" path="/people/employees/import" applyLabel="Import staff"
        template={"employee_no,full_name,join_date,department,designation,campus,annual_leave_days\nT-104,Meena Rao,2026-06-01,SCI,ASST_PROF,MAIN,12"}
        summary={(r) => <>{String(r.create)} new staff record(s){Array.isArray(r.skipped_existing) && r.skipped_existing.length ? `, ${r.skipped_existing.length} already on file` : ""}.</>} />
    </section>
  );
}

function FeeImport({ me, canStage, canPost }: { me: string; canStage: boolean; canPost: boolean }) {
  const list = useApi<Batch[]>("/finance/fee-imports");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function act(b: Batch, path: string) {
    setErr(null);
    try { await api(`/finance/fee-imports/${b.id}/${path}`, { body: {} }); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="grid-2">
      {canStage && (
        <section className="card" aria-labelledby="fi-h">
          <h2 id="fi-h" className="h3">Import fee dues</h2>
          <p className="meta">Required: admission_no, fee_head, amount (in rupees). Optional: due_date, description. The file becomes a batch; a different person in finance checks and posts it before any invoice is raised.</p>
          <CsvImport id="fi" path="/finance/fee-imports" extra={{ note: note || null }} applyLabel="Create batch for review" onApplied={list.reload}
            template={"admission_no,fee_head,amount,due_date,description\nA-1001,TUITION,12500,2027-01-10,Term 3 tuition"}
            summary={(r) => <>{String(r.students)} student(s), total <MoneyText minor={Number(r.total_minor)} />.</>}>
            <label htmlFor="fi-note">Note for the reviewer</label>
            <input id="fi-note" className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder="For example: Term 3 dues from the old system" />
          </CsvImport>
        </section>
      )}
      <section className="card" aria-labelledby="fb-h">
        <h2 id="fb-h" className="h3">Batches</h2>
        {err ? <ApiErrorView error={err} /> : null}
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No batches yet" /> : (
          <ul className="item-list">{list.data.map((b) => (
            <li key={b.id}><div style={{ flex: "1 1 100%" }} className="stack">
              <div><strong>{b.number}</strong> <StatusBadge status={b.status} /> <span className="meta">· {formatDateTime(b.staged_at)}</span></div>
              <div>{b.row_count} line(s) for {b.student_count} student(s), total <MoneyText minor={b.total_minor} />{b.note ? <span className="meta"> · {b.note}</span> : null}</div>
              {b.status === "posted" && <div className="meta">{b.invoice_count} invoice(s) raised{b.posted_at ? ` on ${formatDateTime(b.posted_at)}` : ""}</div>}
              {b.status === "staged" && (
                <div className="btn-row">
                  {canPost && b.staged_by !== me && <button type="button" className="btn btn-primary btn-sm" onClick={() => act(b, "post")}>Post to ledger</button>}
                  {canPost && b.staged_by === me && <span className="meta">You created this batch, so someone else must post it.</span>}
                  {canStage && <button type="button" className="btn btn-ghost btn-sm" onClick={() => act(b, "cancel")}>Cancel batch</button>}
                </div>
              )}
            </div></li>))}
          </ul>
        )}
      </section>
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="imports"><Imports /></ModuleGate>;
}
