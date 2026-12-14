"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ErrorSummary, Field, PageHead, useUnsavedGuard } from "@/design/components";
import { ApiErrorView, DeniedState } from "@/design/states";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import { fieldErrors, useApi } from "@/lib/useApi";

type Campus = { id: string; code: string; name: string };
type Section = { id: string; name: string; campus_id: string; capacity: number; enrolled: number };

function NewStudent() {
  const router = useRouter();
  const { caps } = useSession();
  const campuses = useApi<Campus[]>("/institution/campuses");
  const sections = useApi<Section[]>("/academics/sections");
  const [f, setF] = useState({ campus_id: "", admission_no: "", first_name: "", last_name: "", date_of_birth: "", gender: "", is_adult: false, section_id: "", roll_no: "" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [apiError, setApiError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const dirty = Object.values(f).some((v) => v !== "" && v !== false);
  useUnsavedGuard(dirty && !busy);

  if (!caps?.permissions.includes("students.student.create")) return <DeniedState title="Not permitted for your role" detail="Adding students needs the students.student.create permission." />;

  const set = (k: keyof typeof f, v: string | boolean) => setF((p) => ({ ...p, [k]: v }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Record<string, string> = {};
    if (!f.campus_id) errs.campus_id = "Choose a campus";
    if (!/^[A-Za-z0-9/_-]{1,40}$/.test(f.admission_no)) errs.admission_no = "Admission number: letters, digits, / _ - only (max 40)";
    if (!f.first_name.trim()) errs.first_name = "Enter the first name";
    setErrors(errs);
    if (Object.keys(errs).length) return;
    setBusy(true);
    setApiError(null);
    try {
      const body: Record<string, unknown> = { campus_id: f.campus_id, admission_no: f.admission_no, first_name: f.first_name.trim(), last_name: f.last_name.trim(), is_adult: f.is_adult };
      if (f.date_of_birth) body.date_of_birth = f.date_of_birth;
      if (f.gender) body.gender = f.gender;
      if (f.section_id) { body.section_id = f.section_id; if (f.roll_no) body.roll_no = f.roll_no; }
      const res = await api<{ id: string }>("/students", { body });
      router.push(`/app/students/${res.id}`);
    } catch (err) {
      setBusy(false);
      const fe = fieldErrors(err);
      if (Object.keys(fe).length) setErrors(fe);
      else setApiError(err);
    }
  }

  const secs = (sections.data ?? []).filter((s) => !f.campus_id || s.campus_id === f.campus_id);
  return (
    <>
      <PageHead title="Add student" crumbs={[{ href: "/app", label: "Home" }, { href: "/app/students", label: "Students" }, { label: "Add" }]} />
      <form className="card" onSubmit={submit} noValidate>
        <ErrorSummary errors={errors} />
        {apiError ? <ApiErrorView error={apiError} /> : null}
        <div className="form-grid">
          <Field id="campus_id" label="Campus" required error={errors.campus_id}>
            {(a) => (
              <select {...a} className="select" value={f.campus_id} onChange={(e) => set("campus_id", e.target.value)}>
                <option value="">Select campus</option>
                {(campuses.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name} ({c.code})</option>)}
              </select>
            )}
          </Field>
          <Field id="admission_no" label="Admission number" required error={errors.admission_no}>
            {(a) => <input {...a} className="input" value={f.admission_no} onChange={(e) => set("admission_no", e.target.value)} maxLength={40} autoComplete="off" />}
          </Field>
          <Field id="first_name" label="First name" required error={errors.first_name}>
            {(a) => <input {...a} className="input" value={f.first_name} onChange={(e) => set("first_name", e.target.value)} maxLength={100} />}
          </Field>
          <Field id="last_name" label="Last name" error={errors.last_name}>
            {(a) => <input {...a} className="input" value={f.last_name} onChange={(e) => set("last_name", e.target.value)} maxLength={100} />}
          </Field>
          <Field id="date_of_birth" label="Date of birth" error={errors.date_of_birth}>
            {(a) => <input {...a} type="date" className="input" value={f.date_of_birth} onChange={(e) => set("date_of_birth", e.target.value)} />}
          </Field>
          <Field id="gender" label="Gender" error={errors.gender}>
            {(a) => (
              <select {...a} className="select" value={f.gender} onChange={(e) => set("gender", e.target.value)}>
                <option value="">Prefer not to say</option><option value="female">Female</option><option value="male">Male</option><option value="other">Other</option>
              </select>
            )}
          </Field>
          <Field id="section_id" label="Section (optional)" error={errors.section_id} hint="Enrols the student now; capacity is checked by the server.">
            {(a) => (
              <select {...a} className="select" value={f.section_id} onChange={(e) => set("section_id", e.target.value)}>
                <option value="">Do not enrol yet</option>
                {secs.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.enrolled}/{s.capacity})</option>)}
              </select>
            )}
          </Field>
          <Field id="roll_no" label="Roll number" error={errors.roll_no}>
            {(a) => <input {...a} className="input" value={f.roll_no} onChange={(e) => set("roll_no", e.target.value)} maxLength={20} disabled={!f.section_id} />}
          </Field>
        </div>
        <label className="check"><input type="checkbox" checked={f.is_adult} onChange={(e) => set("is_adult", e.target.checked)} /> Student is an adult (18+); guardian visibility follows the student&apos;s policy</label>
        <div className="btn-row" style={{ marginTop: 16 }}>
          <button className="btn btn-primary" type="submit" disabled={busy}>{busy ? "Saving…" : "Save student"}</button>
          <button className="btn btn-ghost" type="button" onClick={() => router.push("/app/students")}>Cancel</button>
        </div>
      </form>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="students"><NewStudent /></ModuleGate>;
}
