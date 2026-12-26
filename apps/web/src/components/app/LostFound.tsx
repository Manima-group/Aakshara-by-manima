"use client";

import { type FormEvent, useState } from "react";
import { Field, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api, apiUpload } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Item = { id: string; description: string; location: string; status: string; found_at: string; my_claim: boolean; has_photo?: boolean; claimant_name?: string | null };
type Check = { id: string; description: string; hidden_marks: string | null; claimant_name: string | null; claim_details: string | null; claimed_by: string | null; has_photo: boolean; has_proof: boolean; status: string };

async function upload(file: File | null): Promise<string | null> {
  if (!file) return null;
  const fd = new FormData(); fd.append("file", file);
  return (await apiUpload<{ file_id: string }>("/campus/lost-found/uploads", fd)).file_id;
}

/** Lost & found: everyone sees item, place and date only; the desk logs items, checks claims and records hand-over. */
export function LostFound({ desk, canClaim }: { desk: boolean; canClaim: boolean }) {
  const list = useApi<Item[]>("/campus/lost-found");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [claiming, setClaiming] = useState<Item | null>(null);
  const [checking, setChecking] = useState<string | null>(null);
  const [f, setF] = useState({ description: "", location: "", hidden_marks: "" });
  const [photo, setPhoto] = useState<File | null>(null);
  async function log(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg(null);
    try {
      await api("/campus/lost-found", { body: { ...f, hidden_marks: f.hidden_marks || null, photo_file_id: await upload(photo) } });
      setF({ description: "", location: "", hidden_marks: "" }); setPhoto(null); setMsg("Item logged."); list.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {desk && (
        <form className="card stack" onSubmit={log} aria-labelledby="lf-h">
          <h2 id="lf-h" style={{ fontSize: 16 }}>Log a found item</h2>
          <div className="grid-2">
            <Field id="lf-desc" label="What was found" required>{(a) => <input {...a} className="input" minLength={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}</Field>
            <Field id="lf-loc" label="Where" required>{(a) => <input {...a} className="input" minLength={2} value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} />}</Field>
            <Field id="lf-marks" label="Hidden marks" hint="Only the desk sees these. Ask claimants to describe them.">{(a) => <input {...a} className="input" value={f.hidden_marks} onChange={(e) => setF({ ...f, hidden_marks: e.target.value })} />}</Field>
            <Field id="lf-photo" label="Photo (desk only)">{(a) => <input {...a} type="file" accept="image/png,image/jpeg" onChange={(e) => setPhoto(e.target.files?.[0] ?? null)} />}</Field>
          </div>
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Log item</button></div>
        </form>
      )}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="Nothing in lost & found" /> : (
        <ul className="item-list">{list.data.map((i) => (
          <li key={i.id}><div style={{ flex: 1 }}><strong>{i.description}</strong><div className="meta">Found at {i.location} · {formatDateTime(i.found_at)}{i.my_claim ? " · your claim" : ""}{desk && i.claimant_name ? ` · claimed by ${i.claimant_name}` : ""}</div></div>
            <StatusBadge status={i.status} />
            {canClaim && i.status === "found" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setClaiming(i)}>This is mine</button>}
            {desk && i.status !== "found" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setChecking(i.id)}>Check</button>}
          </li>))}
        </ul>
      )}
      {claiming && <ClaimForm item={claiming} onDone={(m) => { setClaiming(null); if (m) setMsg(m); list.reload(); }} />}
      {checking && <CheckClaim id={checking} onDone={(m) => { setChecking(null); if (m) setMsg(m); list.reload(); }} />}
    </div>
  );
}

function ClaimForm({ item, onDone }: { item: Item; onDone: (m?: string) => void }) {
  const [f, setF] = useState({ claimant_name: "", claim_details: "" });
  const [proof, setProof] = useState<File | null>(null);
  const [err, setErr] = useState<unknown>(null);
  async function send(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api(`/campus/lost-found/${item.id}/claim`, { body: { ...f, proof_file_id: await upload(proof) } }); onDone("Claim sent. The lost & found desk will check it and tell you when to collect."); } catch (x) { setErr(x); }
  }
  return (
    <form className="card stack" onSubmit={send} aria-labelledby="cl-h">
      <h2 id="cl-h" style={{ fontSize: 16 }}>Claim: {item.description}</h2>
      {err ? <ApiErrorView error={err} /> : null}
      <Field id="cl-name" label="Your name" required>{(a) => <input {...a} className="input" minLength={2} value={f.claimant_name} onChange={(e) => setF({ ...f, claimant_name: e.target.value })} />}</Field>
      <Field id="cl-det" label="Describe something only the owner would know" required>{(a) => <textarea {...a} className="textarea" minLength={5} value={f.claim_details} onChange={(e) => setF({ ...f, claim_details: e.target.value })} />}</Field>
      <Field id="cl-proof" label="Proof (optional)" hint="A receipt or photo of you with the item.">{(a) => <input {...a} type="file" accept="application/pdf,image/png,image/jpeg" onChange={(e) => setProof(e.target.files?.[0] ?? null)} />}</Field>
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Send claim</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => onDone()}>Cancel</button></div>
    </form>
  );
}

function CheckClaim({ id, onDone }: { id: string; onDone: (m?: string) => void }) {
  const v = useApi<Check>(`/campus/lost-found/${id}/verification`);
  const [who, setWho] = useState("");
  const [idOk, setIdOk] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  async function act(path: string, body: object, m: string) {
    setErr(null);
    try { await api(`/campus/lost-found/${id}/${path}`, { body }); onDone(m); } catch (x) { setErr(x); }
  }
  async function open(which: string) {
    try { const r = await api<{ url: string }>(`/campus/lost-found/${id}/files/${which}`); window.open(r.url, "_blank", "noopener"); } catch (x) { setErr(x); }
  }
  if (v.loading || !v.data) return v.error ? <ApiErrorView error={v.error} /> : <LoadingState />;
  const c = v.data;
  return (
    <section className="card stack" aria-labelledby="ck-h">
      <h2 id="ck-h" style={{ fontSize: 16 }}>{c.description}</h2>
      {err ? <ApiErrorView error={err} /> : null}
      <p><strong>Hidden marks:</strong> {c.hidden_marks ?? "None recorded"}</p>
      <p><strong>Claim by {c.claimant_name ?? "—"}</strong>{c.claimed_by ? ` (signed in as ${c.claimed_by})` : ""}: {c.claim_details ?? "—"}</p>
      <div className="btn-row">{c.has_photo && <button type="button" className="btn btn-ghost btn-sm" onClick={() => open("photo")}>Item photo</button>}{c.has_proof && <button type="button" className="btn btn-ghost btn-sm" onClick={() => open("proof")}>Claimant&apos;s proof</button>}</div>
      {c.status === "claimed" && <div className="btn-row">
        <button type="button" className="btn btn-primary btn-sm" onClick={() => act("verify", { verified: true }, "Claim accepted. Record the hand-over when they collect it.")}>Claim matches</button>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => act("verify", { verified: false }, "Claim declined. The item is back on the list.")}>Does not match</button></div>}
      {c.status === "verified" && <form className="stack" onSubmit={(e) => { e.preventDefault(); act("collect", { collected_by_name: who, id_checked: idOk }, "Hand-over recorded."); }}>
        <Field id="ck-who" label="Collected by" required>{(a) => <input {...a} className="input" minLength={2} value={who} onChange={(e) => setWho(e.target.value)} />}</Field>
        <label><input type="checkbox" checked={idOk} onChange={(e) => setIdOk(e.target.checked)} /> I checked their ID or school card</label>
        <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Record hand-over</button></div></form>}
      <div><button type="button" className="btn btn-ghost btn-sm" onClick={() => onDone()}>Close</button></div>
    </section>
  );
}
