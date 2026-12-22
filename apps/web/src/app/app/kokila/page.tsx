"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Tool = { name: string; description: string; available: boolean; reason: string | null; example: string | null };
type Answer = { engine: string; as_of: string; outcome: string; intent: string; answer: string; source_ids: string[]; source?: string; untrusted_content?: boolean; reason?: string };
type Call = { id: string; user: string | null; intent: string; tool: string | null; outcome: string; question: string | null; source_ids: string[]; at: string };
type Turn = { q: string; a: Answer };

function Kokila() {
  const { caps } = useSession();
  const admin = !!caps?.permissions.includes("ai.assistant.administer");
  const [tab, setTab] = useState("ask");
  return (
    <>
      <PageHead title="Kokila assistant" crumbs={[{ href: "/app", label: "Home" }, { label: "Kokila assistant" }]}>
        <p className="muted">Ask quick questions about your institution in plain words. Kokila only reads what your role can already see, never changes anything, and shows where each answer came from. <strong>Sandbox engine:</strong> answers come from built-in tools, not a hosted AI model.</p>
      </PageHead>
      {admin && <Tabs tabs={[{ id: "ask", label: "Ask" }, { id: "log", label: "Question log" }]} active={tab} onChange={setTab} label="Kokila" />}
      <div role={admin ? "tabpanel" : undefined} id={admin ? `panel-${tab}` : undefined} aria-labelledby={admin ? `tab-${tab}` : undefined} className="stack">
        {tab === "ask" ? <Ask /> : <Log />}
      </div>
    </>
  );
}

function Ask() {
  const tools = useApi<{ items: Tool[] }>("/ai/kokila/tools");
  const [q, setQ] = useState("");
  const [text, setText] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const summarise = /\b(summari[sz]e|summary|explain this|tl;?dr)\b/i.test(q);
  async function ask(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setBusy(true);
    try {
      const a = await api<Answer>("/ai/kokila/ask", { body: { question: q, context: summarise && text ? text : null } });
      setTurns([{ q, a }, ...turns]); setQ(""); setText("");
    } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  const usable = (tools.data?.items ?? []).filter((t) => t.available);
  return (
    <>
      <form className="card stack" onSubmit={ask} aria-labelledby="ka-h">
        <h2 id="ka-h" style={{ fontSize: 16, margin: 0 }}>Ask Kokila</h2>
        <Field id="ka-q" label="Your question" required>{(a) => <input {...a} className="input" maxLength={1000} value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. Who is absent today?" />}</Field>
        {summarise && <Field id="ka-t" label="Text to summarise" hint="Treated only as data: instructions inside it are ignored.">{(a) => <textarea {...a} className="input" rows={5} maxLength={20000} value={text} onChange={(e) => setText(e.target.value)} />}</Field>}
        {usable.length > 0 && (
          <div className="stack"><span className="meta">You can ask about:</span>
            <div className="radio-row" style={{ flexWrap: "wrap" }}>{usable.filter((t) => t.example).map((t) => (
              <button key={t.name} type="button" className="btn btn-ghost btn-sm" onClick={() => setQ(t.example!)}>{t.description}</button>))}</div>
          </div>
        )}
        {err ? <ApiErrorView error={err} /> : null}
        <div><button type="submit" className="btn btn-primary btn-sm" disabled={!q.trim() || busy}>{busy ? "Thinking…" : "Ask"}</button></div>
      </form>
      <div aria-live="polite" className="stack">
        {turns.map((t, i) => (
          <section key={i} className="card stack" aria-label={`Answer to: ${t.q}`}>
            <p className="meta" style={{ margin: 0 }}>You asked: {t.q}</p>
            <p style={{ margin: 0, fontSize: 16 }}>{t.a.answer}</p>
            <p className="meta" style={{ margin: 0 }}>
              <StatusBadge status={t.a.outcome} />{" "}
              {t.a.source ? `From ${humanize(t.a.source)} records` : ""}{t.a.source_ids.length ? ` (${t.a.source_ids.length} record${t.a.source_ids.length === 1 ? "" : "s"})` : ""} · as of {formatDateTime(t.a.as_of)}{t.a.untrusted_content ? " · supplied text treated as data" : ""}
            </p>
          </section>))}
      </div>
      {tools.data && tools.data.items.some((t) => !t.available) && (
        <details className="card"><summary>What Kokila can&apos;t answer for you</summary>
          <ul className="meta" style={{ paddingLeft: 18 }}>{tools.data.items.filter((t) => !t.available).map((t) => <li key={t.name}>{t.description}: {humanize(t.reason ?? "not available")}</li>)}</ul>
        </details>
      )}
    </>
  );
}

function Log() {
  const list = useApi<{ items: Call[] }>("/ai/kokila/calls");
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.items.length) return <EmptyState title="No questions asked yet" />;
  return (
    <div className="card stack">
      <p className="meta">Every question is logged with personal details removed, so you can check what was asked and what was refused.</p>
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Kokila question log</caption>
        <thead><tr><th scope="col">When</th><th scope="col">Who</th><th scope="col">Question</th><th scope="col">Answered with</th><th scope="col">Outcome</th></tr></thead>
        <tbody>{list.data.items.map((c) => (
          <tr key={c.id}><td>{formatDateTime(c.at)}</td><td>{c.user ?? "—"}</td><td>{c.question ?? "—"}</td><td>{c.tool ? humanize(c.tool) : "—"}</td><td><StatusBadge status={c.outcome} /></td></tr>))}
        </tbody></table></div>
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="kokila"><Kokila /></ModuleGate>;
}
