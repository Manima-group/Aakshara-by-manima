"use client";

import { useState } from "react";
import { StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatMinor, humanize } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Drive = { id: string; employer: string | null; role_title: string; ctc_minor: number | null; drive_date: string | null; status: string; eligible?: boolean; eligibility?: string; my_stage?: string | null };
type Mine = { consent: { active: boolean; headline: string | null; granted_at: string | null }; applications: { id: string; drive_id: string; role_title: string; employer: string; stage: string; drive_date: string | null; offer: { id: string; status: string; ctc_minor: number | null } | null }[] };

const ctc = (m: number | null) => (m ? `${formatMinor(m)} a year` : "Not stated");

/** A student's own placements: profile-sharing consent, open drives with eligibility, applications and offers. */
export function StudentPlacements() {
  const me = useApi<Mine>("/career/me");
  const drives = useApi<Drive[]>("/career/drives");
  const [headline, setHeadline] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const reload = () => { me.reload(); drives.reload(); };
  async function call(path: string, body: unknown, done: string) {
    setErr(null); setMsg(null);
    try { await api(path, { body }); setMsg(done); reload(); } catch (x) { setErr(x); }
  }
  if (me.loading || !me.data) return me.error ? <ApiErrorView error={me.error} onRetry={me.reload} /> : <LoadingState />;
  const c = me.data.consent;
  const open = (drives.data ?? []).filter((d) => d.status === "open");
  const offerBy = new Map(me.data.applications.map((a) => [a.drive_id, a.offer?.status]));
  return (
    <div className="stack">
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <section className="card stack" aria-labelledby="pc-h">
        <h2 id="pc-h" style={{ fontSize: 16, margin: 0 }}>Profile sharing</h2>
        {c.active ? (
          <div className="filter-bar"><span className="badge badge-ok">✓ Sharing</span><span>{c.headline ?? "No headline"}</span>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => call("/career/profile-consent/revoke", {}, "You stopped sharing your profile. Employers no longer see your details.")}>Stop sharing</button></div>
        ) : (
          <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); call("/career/profile-consent", { headline: headline || null }, "Your profile can now be shared with employers you apply to."); }}>
            <label htmlFor="pc-head">Headline</label>
            <input id="pc-head" className="input" style={{ maxWidth: 360 }} maxLength={200} placeholder="e.g. Final-year B.Sc. Computer Science" value={headline} onChange={(e) => setHeadline(e.target.value)} />
            <button type="submit" className="btn btn-primary btn-sm">Allow sharing</button>
          </form>
        )}
        <p className="meta">You must allow sharing before you apply. You can stop at any time.</p>
      </section>
      <section className="card stack" aria-labelledby="od-h">
        <h2 id="od-h" style={{ fontSize: 16, margin: 0 }}>Open drives</h2>
        {drives.loading ? <LoadingState /> : drives.error ? <ApiErrorView error={drives.error} onRetry={drives.reload} /> : !open.length ? <EmptyState title="No drives open right now" /> : (
          <ul className="item-list">{open.map((d) => (
            <li key={d.id}>
              <div style={{ flex: 1 }}><strong>{d.role_title}</strong> · {d.employer}<div className="meta">{ctc(d.ctc_minor)}{d.drive_date ? ` · drive on ${formatDate(d.drive_date)}` : ""}</div></div>
              {d.my_stage ? <StatusBadge status={offerBy.get(d.id) ?? d.my_stage} /> : d.eligible ? (
                <button type="button" className="btn btn-primary btn-sm" disabled={!c.active} onClick={() => call(`/career/drives/${d.id}/apply`, {}, `Applied for ${d.role_title}.`)}>Apply</button>
              ) : <span className="meta">Not eligible: {humanize(d.eligibility ?? "")}</span>}
            </li>))}
          </ul>
        )}
      </section>
      <section className="card stack" aria-labelledby="ma-h">
        <h2 id="ma-h" style={{ fontSize: 16, margin: 0 }}>My applications</h2>
        {!me.data.applications.length ? <EmptyState title="You have not applied yet" /> : (
          <ul className="item-list">{me.data.applications.map((a) => (
            <li key={a.id}>
              <div style={{ flex: 1 }}><strong>{a.role_title}</strong> · {a.employer}{a.offer ? <div className="meta">Offer: {ctc(a.offer.ctc_minor)}</div> : null}</div>
              <StatusBadge status={a.offer ? a.offer.status : a.stage} />
              {a.offer?.status === "offered" && <div className="btn-row">
                <button type="button" className="btn btn-primary btn-sm" onClick={() => call(`/career/offers/${a.offer!.id}/decision`, { accept: true }, `You accepted the offer from ${a.employer}.`)}>Accept</button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => call(`/career/offers/${a.offer!.id}/decision`, { accept: false }, "Offer declined.")}>Decline</button>
              </div>}
            </li>))}
          </ul>
        )}
      </section>
    </div>
  );
}

