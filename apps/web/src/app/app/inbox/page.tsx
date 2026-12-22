"use client";

import Link from "next/link";
import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { MoneyText, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Item = {
  id: string; kind: string; title: string; detail: string | null; assignee_role: string | null; status: string;
  amount_minor: number | null; currency: string | null; created_at: string | null; resolution: string | null;
  link?: { href: string; label: string } | null;
};
type Approvals = { items: { key: string; label: string; count: number; href: string }[]; total: number };

function Waiting() {
  const a = useApi<Approvals>("/inbox/approvals");
  if (a.loading || a.error || !a.data) return null;
  return (
    <section className="card next-step" aria-labelledby="wait-h">
      <h2 id="wait-h" className="h3">Waiting for your decision{a.data.total ? ` (${a.data.total})` : ""}</h2>
      {!a.data.items.length ? <p className="meta">Nothing needs your approval right now.</p> : (
        <ul className="pick-list">
          {a.data.items.map((i) => <li key={i.key}><Link className="btn btn-primary btn-sm" href={i.href}>{i.label} · {i.count}</Link></li>)}
        </ul>
      )}
    </section>
  );
}

function CloseForm({ item, onDone }: { item: Item; onDone: () => void }) {
  const [resolution, setResolution] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function submit(status: "done" | "dismissed") {
    if (resolution.trim().length < 3) { setErr(new Error("Add a short note (at least 3 characters).")); return; }
    setBusy(true); setErr(null);
    try { await api(`/inbox/${item.id}/close`, { body: { status, resolution: resolution.trim() } }); onDone(); }
    catch (e) { setErr(e); } finally { setBusy(false); }
  }
  return (
    <div className="stack-sm">
      <label htmlFor={`res-${item.id}`}>Resolution note</label>
      <input id={`res-${item.id}`} className="input" maxLength={1000} value={resolution} onChange={(e) => setResolution(e.target.value)} />
      {err ? <ApiErrorView error={err} /> : null}
      <div className="row-gap">
        <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => submit("done")}>Mark done</button>
        <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => submit("dismissed")}>Dismiss</button>
      </div>
    </div>
  );
}

function Inbox() {
  const [tab, setTab] = useState("open");
  const { data, error, loading, reload } = useApi<{ items: Item[] }>(`/inbox?status=${tab}`);
  return (
    <>
      <PageHead title="Inbox" crumbs={[{ href: "/app", label: "Home" }, { label: "Inbox" }]}>
        <p className="muted">Requests from other modules that need someone in your role: refund reviews, payables, grade mapping and automation tasks. Nothing here moves money on its own.</p>
      </PageHead>
      <Waiting />
      <Tabs label="Inbox status" active={tab} onChange={setTab} tabs={[{ id: "open", label: "Open" }, { id: "done", label: "Done" }, { id: "dismissed", label: "Dismissed" }]} />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {loading ? <LoadingState /> : error ? <ApiErrorView error={error} onRetry={reload} /> :
          !data?.items.length ? <EmptyState title="Nothing waiting">New requests for your role appear here.</EmptyState> : (
            <ul className="card-list">
              {data.items.map((w) => (
                <li key={w.id} className="card">
                  <div className="row-between">
                    <h2 className="h3">{w.title}</h2>
                    <StatusBadge status={w.status} />
                  </div>
                  <p className="muted">{humanize(w.kind)} · for {humanize(w.assignee_role ?? "you")} · {formatDateTime(w.created_at)}
                    {w.amount_minor != null && <> · <MoneyText minor={w.amount_minor} currency={w.currency ?? "INR"} /></>}</p>
                  {w.detail && <p>{w.detail}</p>}
                  {w.link && <p><Link href={w.link.href}>{w.link.label} →</Link></p>}
                  {w.resolution && <p><strong>Resolution:</strong> {w.resolution}</p>}
                  {w.status === "open" && <CloseForm item={w} onDone={reload} />}
                </li>
              ))}
            </ul>
          )}
      </div>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="inbox"><Inbox /></ModuleGate>;
}
