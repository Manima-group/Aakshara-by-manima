"use client";

import Link from "next/link";
import { use, useState, type ReactNode } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";
import { STEPS, stepIndex, poolLabel, type Campus, type Pool, type Structure } from "../shared";

type Detail = {
  id: string; application_no: string; status: string; student_name: string; student_dob: string | null; version: number; submitted_at: string | null;
  contact_email: string; contact_phone: string | null; guardian_name: string | null; applicant_type: string; score: number | null; student_id: string | null;
  seat_pool: { id: string; academic_year_id: string; campus_id: string; grade_id: string | null; program_id: string | null; category: string; available: number } | null;
  reservation: { id: string; status: string; expires_at: string } | null;
  offers: { id: string; status: string; created_by_me: boolean; expires_at: string | null }[];
  documents: { id: string; doc_type: string; review_status: string }[];
};
type Section = { id: string; name: string; campus_id: string; grade_id: string | null; program_id: string | null; capacity: number; enrolled: number };
type FeeTpl = { id: string; code: string; name: string; versions: { id: string; version_no: number; status: string }[] };

function Stepper({ at }: { at: number }) {
  return (
    <ol className="journey" aria-label="Admission progress">
      {STEPS.map((s, i) => (
        <li key={s.key} className={i < at ? "done" : i === at ? "now" : ""} aria-current={i === at ? "step" : undefined}>
          <span className="journey-dot" aria-hidden="true">{i < at ? "✓" : i + 1}</span><span>{s.label}</span>
        </li>
      ))}
    </ol>
  );
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return <section className="card next-step" aria-labelledby="ns-h"><h2 id="ns-h" className="h3">Next step: {title}</h2>{children}</section>;
}

function DetailView({ id }: { id: string }) {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const d = useApi<Detail>(`/admissions/applications/${id}`);
  const pools = useApi<Pool[]>("/admissions/seat-pools");
  const st = useApi<Structure>("/academics/structure");
  const campuses = useApi<Campus[]>("/institution/campuses");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [reason, setReason] = useState("");
  if (d.loading && !d.data) return <LoadingState />;
  if (d.error) return <ApiErrorView error={d.error} onRetry={d.reload} />;
  const a = d.data!;
  const offer = [...a.offers].reverse().find((o) => !["cancelled", "declined"].includes(o.status));
  const at = stepIndex(a.status, !!a.reservation, offer?.status);
  const run = async (path: string, body?: unknown) => {
    setBusy(true); setErr(null);
    try { await api(path, { body: body ?? {} }); d.reload(); pools.reload(); } catch (x) { setErr(x); } finally { setBusy(false); }
  };
  const final = ["enrolled", "cancelled", "rejected", "declined"].includes(a.status);
  return (
    <>
      <PageHead title={a.student_name} crumbs={[{ href: "/app", label: "Home" }, { href: "/app/admissions", label: "Admissions" }, { label: a.application_no }]}
        actions={!final && can("admissions.application.update") ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => setCancelOpen(true)}>Cancel application</button> : undefined}>
        <p className="muted">Application {a.application_no} · <StatusBadge status={a.status} /> · Seat: {poolLabel(pools.data?.find((p) => p.id === a.seat_pool?.id), st.data, campuses.data)}</p>
      </PageHead>
      {!["cancelled", "rejected", "declined"].includes(a.status) && <Stepper at={at} />}
      {err ? <ApiErrorView error={err} /> : null}
      <NextStep a={a} offer={offer} can={can} busy={busy} run={run} />
      <section className="card" aria-labelledby="ap-h" style={{ marginTop: 16 }}>
        <h2 id="ap-h" className="h3">Application details</h2>
        <dl className="dl">
          <dt>Student</dt><dd>{a.student_name}</dd>
          <dt>Date of birth</dt><dd>{a.student_dob ? formatDate(`${a.student_dob}T00:00:00`) : "—"}</dd>
          <dt>Parent / guardian</dt><dd>{a.guardian_name ?? "—"}</dd>
          <dt>Parent email</dt><dd>{a.contact_email}</dd>
          <dt>Parent phone</dt><dd>{a.contact_phone ?? "—"}</dd>
          <dt>Submitted</dt><dd>{a.submitted_at ? formatDateTime(a.submitted_at) : "—"}</dd>
          <dt>Assessment score</dt><dd>{a.score ?? "—"}</dd>
          <dt>Seat hold</dt><dd>{a.reservation ? `${humanize(a.reservation.status)}, until ${formatDateTime(a.reservation.expires_at)}` : "None"}</dd>
          <dt>Documents</dt><dd>{a.documents.length ? a.documents.map((x) => `${humanize(x.doc_type)} (${humanize(x.review_status)})`).join(", ") : "None uploaded"}</dd>
        </dl>
      </section>
      <ConfirmDialog open={cancelOpen} title={`Cancel ${a.application_no}?`} destructive confirmLabel="Cancel application"
        body="Any held seat is released and any paid application fee goes to the refund workflow." onCancel={() => setCancelOpen(false)}
        onConfirm={() => { setCancelOpen(false); run(`/admissions/applications/${a.id}/cancel`, { reason }); }}>
        <Field id="cx_reason" label="Reason" required hint="At least 5 characters">{(p) => <textarea {...p} className="textarea" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </>
  );
}

function ReturnDocs({ a, held, can, busy, run }: { a: Detail; held: Detail["documents"]; can: (p: string) => boolean; busy: boolean; run: (p: string, b?: unknown) => Promise<void> }) {
  const [note, setNote] = useState("");
  return (
    <Panel title="return original documents">
      <p>This application is {humanize(a.status)}. Record each original document as you hand it back to the family.</p>
      <Field id="rd_note" label="How it was returned" required hint="For example: handed to the mother, receipt signed">{(p) => <input {...p} className="input" value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
      <ul className="item-list">{held.map((d) => (
        <li key={d.id}>{humanize(d.doc_type)} <button type="button" className="btn btn-ghost btn-sm" disabled={busy || note.trim().length < 3 || !can("admissions.application.update")}
          onClick={() => run(`/admissions/documents/${d.id}/return`, { note })}>Mark returned</button></li>))}
      </ul>
    </Panel>
  );
}

function NextStep({ a, offer, can, busy, run }: { a: Detail; offer?: Detail["offers"][number]; can: (p: string) => boolean; busy: boolean; run: (p: string, b?: unknown) => Promise<void> }) {
  const [decision, setDecision] = useState("shortlisted");
  const [note, setNote] = useState("");
  if (a.status === "enrolled") return <EnrolledNext a={a} />;
  if (["cancelled", "rejected", "declined"].includes(a.status)) {
    const held = a.documents.filter((d) => d.review_status !== "returned");
    if (!held.length) return <Panel title="none"><p>This application is {humanize(a.status)}. No further steps.</p></Panel>;
    return <ReturnDocs a={a} held={held} can={can} busy={busy} run={run} />;
  }
  if (a.status === "accepted") return <Enrol a={a} canFees={can("finance.invoice.create") && can("finance.fee.read")} />;
  if (offer?.status === "issued")
    return (
      <Panel title="record the parent's answer">
        <p>The offer has been issued. Record whether the parent accepts the seat.</p>
        <div className="btn-row">
          <button className="btn btn-primary" disabled={busy || !can("admissions.application.update")} onClick={() => run(`/admissions/offers/${offer.id}/respond`, { accept: true })}>Parent accepted</button>
          <button className="btn btn-ghost" disabled={busy || !can("admissions.application.update")} onClick={() => run(`/admissions/offers/${offer.id}/respond`, { accept: false, reason: "Parent declined" })}>Parent declined</button>
        </div>
      </Panel>
    );
  if (offer?.status === "pending_approval")
    return (
      <Panel title="second approval of the offer">
        {offer.created_by_me
          ? <p>You made this offer, so a different person must approve it (for example the principal). It will appear in their Inbox.</p>
          : <><p>Approve the offer to issue it to the parent.</p>
            <button className="btn btn-primary" disabled={busy || !can("admissions.offer.approve")} onClick={() => run(`/admissions/offers/${offer.id}/approve`)}>Approve offer</button></>}
      </Panel>
    );
  if (a.reservation?.status === "held")
    return (
      <Panel title="make an offer">
        <p>A seat is held until {formatDateTime(a.reservation.expires_at)}. Make the offer; a second person approves it before the parent sees it.</p>
        <button className="btn btn-primary" disabled={busy || !can("admissions.offer.create")} onClick={() => run(`/admissions/applications/${a.id}/offers`)}>Make offer</button>
      </Panel>
    );
  return (
    <Panel title={a.status === "submitted" ? "verify the application" : "hold a seat"}>
      <div className="grid-2">
        <div>
          <h3 className="h4">1. Verification decision</h3>
          <Field id="rv_dec" label="Decision" required>{(p) => <select {...p} className="select" value={decision} onChange={(e) => setDecision(e.target.value)}>{["under_review", "shortlisted", "waitlisted", "rejected"].map((x) => <option key={x} value={x}>{humanize(x)}</option>)}</select>}</Field>
          <Field id="rv_note" label="Note" required hint="For example: documents checked, birth certificate matches">{(p) => <textarea {...p} className="textarea" value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
          <button className="btn btn-primary" disabled={busy || note.trim().length < 3 || !can("admissions.application.review")}
            onClick={() => run(`/admissions/applications/${a.id}/review`, { decision, reason: note.trim(), version: a.version }).then(() => setNote(""))}>Save decision</button>
        </div>
        <div>
          <h3 className="h4">2. Hold a seat</h3>
          <p className="muted">{a.seat_pool ? `${a.seat_pool.available} seat(s) free in this pool.` : ""} Holding a seat reserves it while the offer is approved.</p>
          <button className="btn btn-primary" disabled={busy || !can("admissions.seat.reserve") || a.status === "submitted"} onClick={() => run(`/admissions/applications/${a.id}/reserve`)}>Hold seat</button>
          {a.status === "submitted" && <p className="small muted">Verify the application first.</p>}
        </div>
      </div>
    </Panel>
  );
}

function Enrol({ a, canFees }: { a: Detail; canFees: boolean }) {
  const sp = a.seat_pool!;
  const secs = useApi<Section[]>(`/academics/sections?academic_year_id=${sp.academic_year_id}`);
  const tpls = useApi<FeeTpl[]>(canFees ? "/finance/fee-templates" : null);
  const [f, setF] = useState({ section_id: "", admission_no: "", fee_template_version_id: "" });
  const [err, setErr] = useState<unknown>(null);
  const [done, setDone] = useState<{ student_id: string; fees: { created: number } | null } | null>(null);
  const matching = (secs.data ?? []).filter((s) => s.campus_id === sp.campus_id && (sp.grade_id ? s.grade_id === sp.grade_id : s.program_id === sp.program_id));
  const versions = (tpls.data ?? []).flatMap((t) => t.versions.filter((v) => v.status === "published").map((v) => ({ id: v.id, label: `${t.name} (v${v.version_no})` })));
  async function enrol() {
    setErr(null);
    try {
      setDone(await api(`/admissions/applications/${a.id}/convert`, { body: { section_id: f.section_id, admission_no: f.admission_no.trim(), fee_template_version_id: f.fee_template_version_id || null } }));
    } catch (x) { setErr(x); }
  }
  if (done) return <EnrolledNext a={{ ...a, student_id: done.student_id }} feesCreated={done.fees?.created} />;
  return (
    <Panel title="enrol the student">
      <p>The parent accepted. Enrolling creates the student record, puts them in a class, links the parent and (optionally) raises the fee invoice in one step.</p>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="form-grid">
        <Field id="en_sec" label="Class section" required>{(p) => <select {...p} required className="select" value={f.section_id} onChange={(e) => setF({ ...f, section_id: e.target.value })}><option value="">Select</option>{matching.map((s) => <option key={s.id} value={s.id} disabled={s.enrolled >= s.capacity}>{s.name} ({s.enrolled}/{s.capacity})</option>)}</select>}</Field>
        <Field id="en_no" label="Admission number" required hint="Letters, numbers, / _ -">{(p) => <input {...p} required className="input" value={f.admission_no} onChange={(e) => setF({ ...f, admission_no: e.target.value })} />}</Field>
        {canFees && <Field id="en_fee" label="Fee plan to assess" hint="Creates the student's invoice now">{(p) => <select {...p} className="select" value={f.fee_template_version_id} onChange={(e) => setF({ ...f, fee_template_version_id: e.target.value })}><option value="">Do not assess fees now</option>{versions.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}</select>}</Field>}
      </div>
      <button className="btn btn-primary" disabled={!f.section_id || !f.admission_no.trim()} onClick={enrol}>Enrol student</button>
    </Panel>
  );
}

function EnrolledNext({ a, feesCreated }: { a: Detail; feesCreated?: number }) {
  return (
    <Panel title="activate the parent's account">
      <p><strong>{a.student_name}</strong> is enrolled{feesCreated ? ` and ${feesCreated} fee invoice was raised` : ""}.
        Send the parent their activation link from the student&apos;s page, Guardians tab. Once they set a password they can see attendance, results and fees, and pay online.</p>
      {a.student_id && <Link className="btn btn-primary" href={`/app/students/${a.student_id}?tab=guardians`}>Open student 360°</Link>}
    </Panel>
  );
}

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <ModuleGate slug="admissions"><DetailView id={id} /></ModuleGate>;
}
