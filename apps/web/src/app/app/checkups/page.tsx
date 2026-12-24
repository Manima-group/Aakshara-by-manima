"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Checkup = { id: string; name: string; kind: string; held_on: string; conducted_by: string | null; status: string; recorded: number };
type Result = { student_id: string; name: string | null; admission_no?: string; height_cm: number | null; weight_kg: number | null; bmi: number | null; vision_left: string | null; vision_right: string | null; dental: string | null; hearing: string | null; findings: string | null; referral: string | null };
type Summary = { recorded: number; referrals: number; vision_follow_up: number; hearing_refer: number; average_bmi: number | null };

function Checkups() {
  const { me } = useSession();
  const clinic = !!me?.roles?.includes("clinic");
  const list = useApi<Checkup[]>("/campus/clinic/checkups");
  const [sel, setSel] = useState<string | null>(null);
  const [f, setF] = useState({ name: "", kind: "general", held_on: "", conducted_by: "" });
  const [err, setErr] = useState<unknown>(null);
  async function create(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { const c = await api<Checkup>("/campus/clinic/checkups", { body: { ...f, conducted_by: f.conducted_by || null } }); setSel(c.id); setF({ ...f, name: "" }); list.reload(); } catch (x) { setErr(x); }
  }
  const cur = list.data?.find((c) => c.id === sel);
  return (
    <>
      <PageHead title="Health checkups" crumbs={[{ href: "/app", label: "Home" }, { href: "/app/clinic", label: "Clinic" }, { label: "Health checkups" }]}>
        <p className="muted">{clinic ? "Run a checkup camp, record each student’s results, then publish so families can see their own child’s results." : "Counts only. Individual results are visible to clinic staff and to each child’s family."}</p>
      </PageHead>
      <div className="grid-2">
        <section className="card stack" aria-labelledby="ck-list">
          <h2 id="ck-list" className="h3">Checkups</h2>
          {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No checkups yet" /> : (
            <ul className="item-list">{list.data.map((c) => (
              <li key={c.id}><div><button type="button" className="link-button" aria-pressed={sel === c.id} onClick={() => setSel(c.id)}><strong>{c.name}</strong></button> <StatusBadge status={c.status} />
                <div className="meta">{humanize(c.kind)} · {formatDate(`${c.held_on}T00:00:00`)} · {c.recorded} recorded</div></div></li>))}
            </ul>
          )}
          {clinic && (
            <form className="stack setup-form" onSubmit={create}>
              <h3 className="h4">New checkup</h3>
              <div className="form-grid">
                <Field id="ck-n" label="Name" required>{(a) => <input {...a} className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Annual medical 2026" />}</Field>
                <Field id="ck-k" label="Type">{(a) => <select {...a} className="select" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{["general", "dental", "vision", "hearing"].map((k) => <option key={k} value={k}>{humanize(k)}</option>)}</select>}</Field>
                <Field id="ck-d" label="Held on" required>{(a) => <input {...a} className="input" type="date" value={f.held_on} onChange={(e) => setF({ ...f, held_on: e.target.value })} />}</Field>
                <Field id="ck-b" label="Doctor or team">{(a) => <input {...a} className="input" value={f.conducted_by} onChange={(e) => setF({ ...f, conducted_by: e.target.value })} />}</Field>
              </div>
              {err ? <ApiErrorView error={err} /> : null}
              <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={f.name.length < 3 || !f.held_on}>Create</button></div>
            </form>
          )}
        </section>
        {cur && (clinic ? <ClinicView key={cur.id} c={cur} onChanged={list.reload} /> : <SummaryView key={cur.id} c={cur} />)}
      </div>
    </>
  );
}

function SummaryView({ c }: { c: Checkup }) {
  const s = useApi<Summary>(`/campus/clinic/checkups/${c.id}/summary`);
  if (s.loading) return <LoadingState />;
  if (s.error) return <ApiErrorView error={s.error} />;
  const x = s.data!;
  return (
    <section className="card stack" aria-labelledby="ck-sum">
      <h2 id="ck-sum" className="h3">{c.name}</h2>
      <div className="s360-kpis">
        <div className="s360-kpi"><div className="meta">Students checked</div><strong>{x.recorded}</strong></div>
        <div className={`s360-kpi${x.referrals ? " warn" : ""}`}><div className="meta">Referred</div><strong>{x.referrals}</strong></div>
        <div className="s360-kpi"><div className="meta">Eye follow-up</div><strong>{x.vision_follow_up}</strong></div>
        <div className="s360-kpi"><div className="meta">Hearing follow-up</div><strong>{x.hearing_refer}</strong></div>
        <div className="s360-kpi"><div className="meta">Average BMI</div><strong>{x.average_bmi ?? "—"}</strong></div>
      </div>
    </section>
  );
}

function ClinicView({ c, onChanged }: { c: Checkup; onChanged: () => void }) {
  const r = useApi<{ results: Result[] }>(`/campus/clinic/checkups/${c.id}/results`);
  const [stu, setStu] = useState<string | null>(null);
  const [f, setF] = useState({ height_cm: "", weight_kg: "", vision_left: "", vision_right: "", dental: "", hearing: "", findings: "", referral: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function save(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      const out = await api<Result>(`/campus/clinic/checkups/${c.id}/results`, { method: "PUT", body: {
        student_id: stu, height_mm: f.height_cm ? Math.round(Number(f.height_cm) * 10) : null, weight_g: f.weight_kg ? Math.round(Number(f.weight_kg) * 1000) : null,
        vision_left: f.vision_left || null, vision_right: f.vision_right || null, dental: f.dental || null, hearing: f.hearing || null, findings: f.findings || null, referral: f.referral || null } });
      setMsg(`Saved for ${out.name}${out.bmi ? ` (BMI ${out.bmi})` : ""}.`); setStu(null); setF({ height_cm: "", weight_kg: "", vision_left: "", vision_right: "", dental: "", hearing: "", findings: "", referral: "" }); r.reload(); onChanged();
    } catch (x) { setErr(x); }
  }
  async function publish() {
    setErr(null);
    try { await api(`/campus/clinic/checkups/${c.id}/publish`, { body: {} }); onChanged(); } catch (x) { setErr(x); }
  }
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <section className="card stack" aria-labelledby="ck-res">
      <h2 id="ck-res" className="h3">{c.name}</h2>
      {err ? <ApiErrorView error={err} /> : null}
      {c.status === "open" ? (
        <>
          <StudentFinder selected={stu} onPick={setStu} />
          {stu && (
            <form className="stack" onSubmit={save}>
              <div className="form-grid">
                <Field id="r-h" label="Height (cm)">{(a) => <input {...a} className="input" type="number" step="0.1" min={40} max={250} value={f.height_cm} onChange={set("height_cm")} />}</Field>
                <Field id="r-w" label="Weight (kg)">{(a) => <input {...a} className="input" type="number" step="0.1" min={5} max={250} value={f.weight_kg} onChange={set("weight_kg")} />}</Field>
                <Field id="r-vl" label="Vision left" hint="For example 6/6">{(a) => <input {...a} className="input" value={f.vision_left} onChange={set("vision_left")} />}</Field>
                <Field id="r-vr" label="Vision right" hint="For example 6/9">{(a) => <input {...a} className="input" value={f.vision_right} onChange={set("vision_right")} />}</Field>
                <Field id="r-d" label="Dental">{(a) => <input {...a} className="input" value={f.dental} onChange={set("dental")} />}</Field>
                <Field id="r-he" label="Hearing">{(a) => <select {...a} className="select" value={f.hearing} onChange={set("hearing")}><option value="">Not tested</option><option value="normal">Normal</option><option value="refer">Refer</option></select>}</Field>
              </div>
              <Field id="r-f" label="Findings">{(a) => <textarea {...a} className="input" rows={2} value={f.findings} onChange={set("findings")} />}</Field>
              <Field id="r-r" label="Advice for the family (shown to them after publishing)">{(a) => <input {...a} className="input" value={f.referral} onChange={set("referral")} />}</Field>
              <div className="btn-row"><button type="submit" className="btn btn-primary">Save result</button></div>
            </form>
          )}
          {msg && <p role="status" className="next-step">{msg}</p>}
        </>
      ) : <p className="meta">Published. Results are final and visible to families.</p>}
      {r.loading ? <LoadingState /> : r.error ? <ApiErrorView error={r.error} /> : !r.data?.results.length ? <p className="meta">No results recorded yet.</p> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Results</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Height</th><th scope="col">Weight</th><th scope="col">BMI</th><th scope="col">Vision L / R</th><th scope="col">Advice</th></tr></thead>
          <tbody>{r.data.results.map((x) => <tr key={x.student_id}><td>{x.name}<div className="meta">{x.admission_no}</div></td><td>{x.height_cm ?? "—"}</td><td>{x.weight_kg ?? "—"}</td><td>{x.bmi ?? "—"}</td><td>{x.vision_left ?? "—"} / {x.vision_right ?? "—"}</td><td>{x.referral ?? ""}</td></tr>)}</tbody>
        </table></div>
      )}
      {c.status === "open" && !!r.data?.results.length && <div className="btn-row"><button type="button" className="btn btn-primary" onClick={publish}>Publish to families</button></div>}
    </section>
  );
}

export default function Page() {
  return <ModuleGate slug="checkups"><Checkups /></ModuleGate>;
}
