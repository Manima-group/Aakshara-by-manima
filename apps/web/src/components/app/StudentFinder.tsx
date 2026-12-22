"use client";

import { useState } from "react";
import { ApiErrorView, LoadingState } from "@/design/states";
import { useApi } from "@/lib/useApi";

type Stu = { id: string; full_name: string; admission_no: string };

/** Search students by name or admission number and pick one. Shared by cashier, library, hostel and transport. */
export function StudentFinder({ selected, onPick }: { selected: string | null; onPick: (id: string | null) => void }) {
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const [label, setLabel] = useState<{ id: string; text: string } | null>(null);
  const res = useApi<{ items: Stu[] }>(term ? `/students?q=${encodeURIComponent(term)}&limit=10` : null);
  return (
    <div className="stack">
      <form className="filter-bar" role="search" onSubmit={(e) => { e.preventDefault(); setTerm(q.trim()); }}>
        <label htmlFor="sf-q">Student</label>
        <input id="sf-q" className="input" style={{ maxWidth: 320 }} placeholder="Name or admission no." value={q} onChange={(e) => setQ(e.target.value)} />
        <button type="submit" className="btn btn-primary btn-sm">Find</button>
        {selected && <button type="button" className="btn btn-ghost btn-sm" onClick={() => onPick(null)}>Clear</button>}
        {selected && label?.id === selected && <span className="badge badge-ok" role="status">Selected: {label.text}</span>}
      </form>
      {term && (res.loading ? <LoadingState /> : res.error ? <ApiErrorView error={res.error} /> : !res.data?.items.length ? <p className="meta">No student matches “{term}”.</p> : (
        <ul className="pick-list">
          {res.data.items.map((s) => (
            <li key={s.id}><button type="button" className={`btn btn-sm ${selected === s.id ? "btn-primary" : "btn-ghost"}`} aria-pressed={selected === s.id} onClick={() => { onPick(s.id); setLabel({ id: s.id, text: `${s.full_name} · ${s.admission_no}` }); setTerm(""); }}>{s.full_name} · {s.admission_no}</button></li>
          ))}
        </ul>
      ))}
    </div>
  );
}
