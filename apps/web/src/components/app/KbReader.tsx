"use client";

import { useState } from "react";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useApi } from "@/lib/useApi";

export type KbItem = { id: string; title: string; category: string; audience: string; status: string; tags: string[]; excerpt?: string; body?: string; helpful: number; not_helpful: number; version: number; updated_at: string };

/** Search and read knowledge base articles. The server returns only what this reader's audience may see. */
export function KbReader({ onEdit }: { onEdit?: (a: KbItem) => void }) {
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const [cat, setCat] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const list = useApi<{ categories: string[]; items: KbItem[] }>(`/connect/kb?${new URLSearchParams({ ...(term ? { q: term } : {}), ...(cat ? { category: cat } : {}) })}`);
  return (
    <div className="stack">
      <form className="filter-bar" role="search" onSubmit={(e) => { e.preventDefault(); setTerm(q.trim()); }}>
        <label htmlFor="kb-q">Search help</label>
        <input id="kb-q" className="input" style={{ maxWidth: 320 }} value={q} onChange={(e) => setQ(e.target.value)} placeholder="For example: pay fees, leave, timetable" />
        <button type="submit" className="btn btn-primary btn-sm">Search</button>
        {list.data && list.data.categories.length > 1 && (
          <>
            <label htmlFor="kb-cat">Topic</label>
            <select id="kb-cat" className="select" value={cat} onChange={(e) => setCat(e.target.value)}>
              <option value="">All topics</option>
              {list.data.categories.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </>
        )}
      </form>
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.items.length ? (
        <EmptyState title={term ? `Nothing matches “${term}”` : "No help articles yet"}>Ask the school office if you cannot find an answer.</EmptyState>
      ) : (
        <ul className="item-list">
          {list.data.items.map((a) => (
            <li key={a.id}><div style={{ flex: "1 1 100%" }}>
              <button type="button" className="link-button" aria-expanded={open === a.id} onClick={() => setOpen(open === a.id ? null : a.id)}><strong>{a.title}</strong></button>
              <span className="meta"> · {a.category}{a.status !== "published" ? ` · ${a.status}` : ""}{onEdit ? ` · for ${a.audience}` : ""}</span>
              {open === a.id ? <Article id={a.id} onEdit={onEdit} /> : <div className="meta">{a.excerpt}</div>}
            </div></li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Article({ id, onEdit }: { id: string; onEdit?: (a: KbItem) => void }) {
  const a = useApi<KbItem>(`/connect/kb/${id}`);
  const [voted, setVoted] = useState(false);
  if (a.loading) return <LoadingState />;
  if (a.error) return <ApiErrorView error={a.error} />;
  const x = a.data!;
  async function vote(helpful: boolean) {
    try { await api(`/connect/kb/${id}/feedback`, { body: { helpful } }); } finally { setVoted(true); }
  }
  return (
    <div className="stack" style={{ paddingTop: 8 }}>
      {(x.body ?? "").split(/\n{2,}/).map((p, i) => <p key={i} style={{ whiteSpace: "pre-line" }}>{p}</p>)}
      <p className="meta">Updated {formatDate(x.updated_at)}{x.tags.length ? ` · ${x.tags.join(", ")}` : ""}</p>
      <div className="btn-row">
        {x.status === "published" && (voted ? <span role="status" className="meta">Thanks for the feedback.</span> : (
          <>
            <span className="meta">Did this help?</span>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => vote(true)}>Yes</button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => vote(false)}>No</button>
          </>
        ))}
        {onEdit && <button type="button" className="btn btn-ghost btn-sm" onClick={() => onEdit(x)}>Edit article</button>}
      </div>
    </div>
  );
}
