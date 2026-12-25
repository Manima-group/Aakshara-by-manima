"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import { Field, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatDateTime, formatMinor } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Mine = { checkup: { id: string; name: string; kind: string; held_on: string; conducted_by: string | null }; student_id: string; name: string | null;
  height_cm: number | null; weight_kg: number | null; bmi: number | null; vision_left: string | null; vision_right: string | null; dental: string | null; hearing: string | null; findings: string | null; referral: string | null };

/** Published health checkup results for this child. */
export function HealthTab({ studentId }: { studentId: string }) {
  const r = useApi<Mine[]>("/campus/clinic/checkups-mine");
  if (r.loading) return <LoadingState />;
  if (r.error) return <ApiErrorView error={r.error} onRetry={r.reload} />;
  const rows = (r.data ?? []).filter((x) => x.student_id === studentId);
  if (!rows.length) return <EmptyState title="No checkup results yet">Results appear here after the school clinic publishes a checkup.</EmptyState>;
  return (
    <ul className="item-list">
      {rows.map((x) => (
        <li key={x.checkup.id}><div style={{ flex: "1 1 100%" }} className="stack">
          <div><strong>{x.checkup.name}</strong> <span className="meta">· {formatDate(`${x.checkup.held_on}T00:00:00`)}{x.checkup.conducted_by ? ` · ${x.checkup.conducted_by}` : ""}</span></div>
          <dl className="dl">
            {x.height_cm != null && <><dt>Height</dt><dd>{x.height_cm} cm</dd></>}
            {x.weight_kg != null && <><dt>Weight</dt><dd>{x.weight_kg} kg</dd></>}
            {x.bmi != null && <><dt>BMI</dt><dd>{x.bmi}</dd></>}
            {(x.vision_left || x.vision_right) && <><dt>Vision (left / right)</dt><dd>{x.vision_left ?? "—"} / {x.vision_right ?? "—"}</dd></>}
            {x.dental && <><dt>Dental</dt><dd>{x.dental}</dd></>}
            {x.hearing && <><dt>Hearing</dt><dd>{x.hearing === "refer" ? "Further test advised" : "Normal"}</dd></>}
            {x.findings && <><dt>Notes</dt><dd>{x.findings}</dd></>}
          </dl>
          {x.referral && <p className="next-step">Advice: {x.referral}</p>}
        </div></li>
      ))}
    </ul>
  );
}

type FamEvent = { id: string; title: string; starts_at: string; status: string; fee_minor: number; currency: string; requires_permission: boolean; seats_left: number; can_register: boolean;
  registration: { id: string; status: string; consent_status: string; can_consent: boolean } | null };

/** Upcoming events for this child: sign up, and give or decline permission when the school asks for it. */
export function EventsTab({ studentId, canRegister, isStudent }: { studentId: string; canRegister: boolean; isStudent: boolean }) {
  const r = useApi<FamEvent[]>(`/campus/events/for-student/${studentId}`);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  async function act(path: string, body: object, done: string) {
    setErr(null); setMsg(null);
    try { await api(path, { body }); setMsg(done); r.reload(); } catch (x) { setErr(x); }
  }
  if (r.loading) return <LoadingState />;
  if (r.error) return <ApiErrorView error={r.error} onRetry={r.reload} />;
  const rows = r.data ?? [];
  if (!rows.length) return <EmptyState title="No upcoming events">Events the school opens for sign-up appear here.</EmptyState>;
  return (
    <div className="stack">
      {msg && <p role="status" className="next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <ul className="item-list">
        {rows.map((e) => (
          <li key={e.id}><div style={{ flex: "1 1 100%" }} className="stack">
            <div><strong>{e.title}</strong> <span className="meta">· {formatDateTime(e.starts_at)}{e.fee_minor ? ` · fee ${formatMinor(e.fee_minor, e.currency)}` : ""}{e.requires_permission ? " · parent permission needed" : ""}</span></div>
            <div className="filter-bar">
              {e.status === "cancelled" ? <StatusBadge status="cancelled" /> : e.registration ? <StatusBadge status={e.registration.status} /> : <span className="meta">{e.seats_left} seat{e.seats_left === 1 ? "" : "s"} left</span>}
              {e.registration?.can_consent && <>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => act(`/campus/events/${e.id}/registrations/${e.registration!.id}/consent`, { decision: "give" }, `Permission given for “${e.title}”.${e.fee_minor ? " The fee is added to your dues." : ""}`)}>Give permission</button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => act(`/campus/events/${e.id}/registrations/${e.registration!.id}/consent`, { decision: "decline" }, `You declined “${e.title}”.`)}>Decline</button>
              </>}
              {canRegister && e.can_register && <button type="button" className="btn btn-ghost btn-sm" onClick={() => act(`/campus/events/${e.id}/registrations`, { student_id: studentId }, isStudent && e.requires_permission ? `Signed up for “${e.title}”. A parent needs to give permission.` : `Signed up for “${e.title}”.`)}>Sign up</button>}
            </div>
          </div></li>
        ))}
      </ul>
    </div>
  );
}

type BarcodeDetectorLike = { detect: (src: CanvasImageSource) => Promise<{ rawValue: string }[]> };

/** Student QR check-in: scan the code on the classroom screen, or type it if the camera is not available. */
export function CheckInTab() {
  const [code, setCode] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [scanning, setScanning] = useState(false);
  const video = useRef<HTMLVideoElement | null>(null);
  const [canScan] = useState(() => typeof window !== "undefined" && "BarcodeDetector" in window && !!navigator.mediaDevices?.getUserMedia);

  async function send(value: string) {
    setErr(null); setMsg("");
    try {
      const r = await api<{ result: string; status: string }>("/academics/attendance/qr/check-in", { body: { code: value.trim() } });
      setMsg(r.result === "checked_in" ? "You are marked present." : `Already recorded as ${r.status}.`); setCode("");
    } catch (x) { setErr(x); }
  }

  useEffect(() => {
    if (!scanning) return;
    let stream: MediaStream | null = null;
    let timer: ReturnType<typeof setInterval> | undefined;
    let stopped = false;
    const Detector = (window as unknown as { BarcodeDetector: new (o: { formats: string[] }) => BarcodeDetectorLike }).BarcodeDetector;
    const det = new Detector({ formats: ["qr_code"] });
    navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } }).then((s) => {
      if (stopped) { s.getTracks().forEach((t) => t.stop()); return; }
      stream = s;
      if (video.current) { video.current.srcObject = s; void video.current.play(); }
      timer = setInterval(async () => {
        if (!video.current) return;
        const found = await det.detect(video.current).catch(() => []);
        if (found[0]?.rawValue) { setScanning(false); void send(found[0].rawValue); }
      }, 400);
    }).catch((e) => { setErr(e); setScanning(false); });
    return () => { stopped = true; if (timer) clearInterval(timer); stream?.getTracks().forEach((t) => t.stop()); };
  }, [scanning]);

  function submit(e: FormEvent) { e.preventDefault(); void send(code); }
  return (
    <div className="stack">
      <p className="muted">When your teacher shows the check-in code, scan it here. The code changes every few seconds, so scan the one on the screen now.</p>
      {canScan && (
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={() => setScanning(!scanning)}>{scanning ? "Stop camera" : "Scan code"}</button>
        </div>
      )}
      {scanning && <video ref={video} muted playsInline aria-label="Camera preview for scanning" style={{ maxWidth: 320, borderRadius: 12 }} />}
      <form className="stack" onSubmit={submit}>
        <Field id="ci-code" label="Or type the code shown under the QR">{(a) => <input {...a} className="input" value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" />}</Field>
        <div className="btn-row"><button type="submit" className="btn btn-ghost" disabled={code.trim().length < 10}>Check in</button></div>
      </form>
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status" className="next-step">{msg}</p>}
    </div>
  );
}
