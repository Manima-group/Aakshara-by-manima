"use client";

import Link from "next/link";
import QRCode from "qrcode";
import { type FormEvent, useEffect, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { sectionLabel } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Sec = { id: string; name: string; year?: string; year_status?: string; subjects: { id: string; name: string }[] };
type Win = { id: string; status: string; closes_at: string; code: string | null; rotates_every_seconds: number; checked_in: number; roster: number;
  not_checked_in?: { student_id: string; name: string; admission_no: string }[] };

function CheckIn() {
  const secs = useApi<Sec[]>("/academics/diary/sections");
  const [f, setF] = useState({ section_id: "", period: "0", subject_id: "", minutes: "10" });
  const [win, setWin] = useState<Win | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const sec = secs.data?.find((s) => s.id === f.section_id);
  async function open(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { setWin(await api<Win>("/academics/attendance/qr", { body: { section_id: f.section_id, period: Number(f.period), subject_id: f.subject_id || null, minutes: Number(f.minutes) } })); } catch (x) { setErr(x); }
  }
  async function close() {
    if (!win) return;
    try { setWin(await api<Win>(`/academics/attendance/qr/${win.id}/close`, { body: {} })); } catch (x) { setErr(x); }
  }
  if (secs.loading) return <LoadingState />;
  if (secs.error) return <ApiErrorView error={secs.error} onRetry={secs.reload} />;
  return (
    <>
      <PageHead title="Class check-in (QR)" crumbs={[{ href: "/app", label: "Home" }, { href: "/app/attendance", label: "Attendance" }, { label: "Class check-in" }]}>
        <p className="muted">Show this code on the classroom screen. Students scan it in their portal and are marked present. The code changes every few seconds, so a photo shared outside the room stops working. Finish the register afterwards for anyone who did not check in; your marks always win.</p>
      </PageHead>
      {!secs.data?.length ? <EmptyState title="No classes">You can open check-in for classes you teach.</EmptyState> : !win || win.status === "closed" ? (
        <div className="grid-2">
          <form className="card stack" aria-labelledby="qr-new" onSubmit={open}>
            <h2 id="qr-new" className="h3">Start check-in</h2>
            <div className="form-grid">
              <Field id="qr-sec" label="Class" required>{(a) => (
                <select {...a} className="select" value={f.section_id} onChange={(e) => setF({ ...f, section_id: e.target.value, subject_id: "" })}>
                  <option value="">Choose a class</option>
                  {secs.data!.map((s) => <option key={s.id} value={s.id}>{sectionLabel(s)}</option>)}
                </select>)}</Field>
              <Field id="qr-per" label="Period" hint="0 for the daily register">{(a) => <input {...a} className="input" type="number" min={0} max={12} value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })} />}</Field>
              {f.period !== "0" && <Field id="qr-sub" label="Subject" required>{(a) => (
                <select {...a} className="select" value={f.subject_id} onChange={(e) => setF({ ...f, subject_id: e.target.value })}>
                  <option value="">Choose a subject</option>
                  {(sec?.subjects ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>)}</Field>}
              <Field id="qr-min" label="Open for (minutes)">{(a) => <input {...a} className="input" type="number" min={2} max={30} value={f.minutes} onChange={(e) => setF({ ...f, minutes: e.target.value })} />}</Field>
            </div>
            {err ? <ApiErrorView error={err} /> : null}
            <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={!f.section_id || (f.period !== "0" && !f.subject_id)}>Show code</button></div>
          </form>
          {win?.not_checked_in && (
            <section className="card" aria-labelledby="qr-miss">
              <h2 id="qr-miss" className="h3">Did not check in ({win.not_checked_in.length})</h2>
              <p className="meta">{win.checked_in} of {win.roster} checked in. Mark the rest in the <Link href="/app/attendance">attendance register</Link>.</p>
              <ul className="item-list">{win.not_checked_in.map((s) => <li key={s.student_id}>{s.name} <span className="meta">· {s.admission_no}</span></li>)}</ul>
            </section>
          )}
        </div>
      ) : <Live win={win} onUpdate={setWin} onClose={close} />}
    </>
  );
}

function Live({ win, onUpdate, onClose }: { win: Win; onUpdate: (w: Win) => void; onClose: () => void }) {
  const [img, setImg] = useState("");
  useEffect(() => {
    const t = setInterval(async () => {
      try { onUpdate(await api<Win>(`/academics/attendance/qr/${win.id}`)); } catch { /* keep the last code; next poll retries */ }
    }, 4000);
    return () => clearInterval(t);
  }, [win.id, onUpdate]);
  useEffect(() => {
    if (win.code) void QRCode.toDataURL(win.code, { width: 360, margin: 1 }).then(setImg);
  }, [win.code]);
  const closes = new Date(win.closes_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
  return (
    <section className="card stack" aria-labelledby="qr-live">
      <h2 id="qr-live" className="h3">Scan to check in</h2>
      <div className="qr-screen">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        {img && <img src={img} width={360} height={360} alt="Check-in QR code. Students scan this in their portal." />}
        {win.code && <code>{win.code}</code>}
      </div>
      <p role="status" aria-live="polite"><strong>{win.checked_in}</strong> of {win.roster} checked in · open until {closes}</p>
      <div className="btn-row"><button type="button" className="btn btn-primary" onClick={onClose}>Close check-in</button></div>
    </section>
  );
}

export default function Page() {
  return <ModuleGate slug="class-check-in"><CheckIn /></ModuleGate>;
}
