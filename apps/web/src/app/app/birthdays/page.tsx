"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { PageHead } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

type B = { kind: "student" | "staff"; id: string; name: string; detail: string | null; on: string; days_away: number; wished_by_me: boolean; can_wish?: boolean };

function Birthdays() {
  const [days, setDays] = useState(7);
  const list = useApi<{ items: B[]; sees_staff: boolean; can_send: boolean }>(`/connect/birthdays?days=${days}`);
  const [msg, setMsg] = useState<Record<string, string>>({});
  const [done, setDone] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function wish(b: B) {
    setErr(null); setDone("");
    try {
      const r = await api<{ recipients: number }>("/connect/birthdays/wish", { body: { kind: b.kind, id: b.id, message: msg[b.id] || null } });
      setDone(`Wish sent to ${b.name}${r.recipients > 1 ? " and their family" : ""} in the app.`); list.reload();
    } catch (x) { setErr(x); }
  }
  const today = list.data?.items.filter((b) => b.days_away === 0) ?? [];
  const later = list.data?.items.filter((b) => b.days_away > 0) ?? [];
  return (
    <>
      <PageHead title="Birthdays" crumbs={[{ href: "/app", label: "Home" }, { label: "Birthdays" }]}>
        <p className="muted">Birthdays in your classes{list.data?.sees_staff ? " and among staff" : ""}. Only the day and month are shown. A wish is an in-app message to the student and their family, or to the staff member. No SMS or WhatsApp is sent.</p>
      </PageHead>
      <div className="filter-bar"><label htmlFor="bd-d">Show the next</label>
        <select id="bd-d" className="select" value={days} onChange={(e) => setDays(Number(e.target.value))}>{[7, 14, 31].map((d) => <option key={d} value={d}>{d} days</option>)}</select></div>
      {err ? <ApiErrorView error={err} /> : null}
      {done && <p role="status" className="next-step">{done}</p>}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : (
        <div className="grid-2">
          <section className="card stack" aria-labelledby="bd-t">
            <h2 id="bd-t" className="h3">Today</h2>
            {!today.length ? <EmptyState title="No birthdays today" /> : (
              <ul className="item-list">{today.map((b) => (
                <li key={b.id}><div><strong>{b.name}</strong> <span className="meta">· {b.kind === "staff" ? "Staff" : b.detail}</span>
                  {list.data?.can_send && !b.wished_by_me && b.can_wish !== false && (
                    <div className="btn-row" style={{ marginTop: 6 }}>
                      <label className="sr-only" htmlFor={`m-${b.id}`}>Your note for {b.name}</label>
                      <input id={`m-${b.id}`} className="input" maxLength={300} placeholder="Add a short note (optional)" value={msg[b.id] ?? ""} onChange={(e) => setMsg({ ...msg, [b.id]: e.target.value })} />
                      <button type="button" className="btn btn-primary btn-sm" onClick={() => wish(b)}>Send wish</button>
                    </div>)}
                  {b.wished_by_me && <div className="meta">You sent a wish today.</div>}
                </div></li>))}
              </ul>
            )}
          </section>
          <section className="card stack" aria-labelledby="bd-u">
            <h2 id="bd-u" className="h3">Coming up</h2>
            {!later.length ? <EmptyState title="None in this period" /> : (
              <ul className="item-list">{later.map((b) => (
                <li key={b.id}><div><strong>{b.name}</strong> <span className="meta">· {b.kind === "staff" ? "Staff" : b.detail}</span><div className="meta">{b.on} · in {b.days_away} day{b.days_away === 1 ? "" : "s"}</div></div></li>))}
              </ul>
            )}
          </section>
        </div>
      )}
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="birthdays"><Birthdays /></ModuleGate>;
}
