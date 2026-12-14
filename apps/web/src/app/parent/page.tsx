"use client";

import { useState } from "react";
import { PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";
import { ParentFees } from "./ParentFees";

type Child = { id: string; admission_no: string; full_name: string; status: string; is_adult: boolean };

/** Guardian / student home: child switcher over /students/mine (server limits to linked, visible children). */
export default function ParentHome() {
  const { me, caps } = useSession();
  const kids = useApi<Child[]>("/students/mine");
  const [sel, setSel] = useState<string | null>(null);
  const isStudent = me.roles.includes("student") && !me.roles.includes("guardian");
  if (kids.loading) return <LoadingState />;
  if (kids.error) return <ApiErrorView error={kids.error} onRetry={kids.reload} />;
  const list = kids.data ?? [];
  const child = list.find((c) => c.id === sel) ?? list[0];
  const on = (k: string) => caps?.features[k]?.state === "enabled";
  const services = [
    { key: "academics.attendance", label: "Attendance" },
    { key: "academics.exams", label: "Results & report cards" },
    { key: "campus.transport", label: "Transport" },
    { key: "connect.messaging", label: "Notices & messages" },
  ];
  return (
    <>
      <PageHead title={isStudent ? "My record" : "My children"}>
        <p className="muted">{me.tenant?.name}</p>
      </PageHead>
      {!list.length ? (
        <EmptyState title="No linked records yet">If you expected to see a child here, ask the school office to verify your guardian link.</EmptyState>
      ) : (
        <>
          {list.length > 1 && (
            <div className="filter-bar" role="group" aria-label="Choose child">
              <label htmlFor="child">Viewing</label>
              <select id="child" className="select" value={child?.id} onChange={(e) => setSel(e.target.value)}>
                {list.map((c) => <option key={c.id} value={c.id}>{c.full_name} ({c.admission_no})</option>)}
              </select>
            </div>
          )}
          {child && (
            <section className="card" aria-labelledby="child-h">
              <h2 id="child-h" className="h3">{child.full_name}</h2>
              <dl className="dl">
                <dt>Admission no.</dt><dd>{child.admission_no}</dd>
                <dt>Status</dt><dd><StatusBadge status={child.status} /></dd>
              </dl>
            </section>
          )}
          {child && on("finance.fees") && <ParentFees key={child.id} studentId={child.id} payEnabled={on("finance.pay")} />}
          <section className="card" aria-labelledby="svc-h">
            <h2 id="svc-h" className="h3">Services</h2>
            <ul>
              {services.map((s) => (
                <li key={s.key}>{s.label}: {on(s.key) ? <span className="badge badge-info">Available in the Aakshara app</span> : <span className="muted">Not enabled by your institution</span>}</li>
              ))}
            </ul>
          </section>
        </>
      )}
    </>
  );
}
