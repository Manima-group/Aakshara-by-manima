"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { QuickActions } from "@/components/app/QuickActions";
import { TeacherDay } from "@/components/app/TeacherDay";
import { PageHead } from "@/design/components";
import { api, ApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";

type Metric = { key: string; label: string; definition: string; value: string; note?: string; href?: string };

const DEFS: { key: string; label: string; definition: string; path: string; href: string; count: (d: unknown) => number }[] = [
  { key: "students", label: "Students in your scope", definition: "Student records you are authorised to see, all statuses.", path: "/students?limit=1", href: "/app/students",
    count: (d) => (d as { total: number }).total },
  { key: "active", label: "Active students", definition: "Students with status Active in your scope.", path: "/students?limit=1&status=active", href: "/app/students",
    count: (d) => (d as { total: number }).total },
  { key: "sections", label: "Sections", definition: "Class sections across all academic years on campuses you can access.", path: "/academics/sections", href: "/app/academics",
    count: (d) => (d as unknown[]).length },
  { key: "campuses", label: "Campuses", definition: "Campuses within your campus scope.", path: "/institution/campuses", href: "",
    count: (d) => (d as unknown[]).length },
  { key: "members", label: "Staff accounts", definition: "Institution memberships with any role and any status.", path: "/institution/members", href: "/app/members",
    count: (d) => (d as unknown[]).length },
];

export default function Dashboard() {
  const { me, caps } = useSession();
  const [metrics, setMetrics] = useState<Metric[] | null>(null);
  const [asOf, setAsOf] = useState<string>("");

  useEffect(() => {
    let alive = true;
    Promise.all(
      DEFS.map(async (d): Promise<Metric> => {
        try {
          const res = await api(d.path);
          return { key: d.key, label: d.label, definition: d.definition, value: d.count(res).toLocaleString("en-IN"), href: d.href };
        } catch (e) {
          const note = e instanceof ApiError
            ? e.code === "feature_not_enabled" ? "Module not enabled" : e.status === 403 ? "Not permitted for your role" : `Unavailable (${e.code})`
            : "Unavailable";
          return { key: d.key, label: d.label, definition: d.definition, value: "—", note };
        }
      }),
    ).then((m) => {
      if (!alive) return;
      setMetrics(m);
      setAsOf(new Date().toISOString());
    });
    return () => { alive = false; };
  }, []);

  const enabled = caps ? Object.values(caps.features).filter((f) => f.state === "enabled").length : 0;
  const t = me.tenant;
  return (
    <>
      <PageHead title={`Welcome, ${me.user.name.split(" ")[0]}`}>
        <p className="muted">
          {t?.name} · {t?.edition === "college" ? "Aakshara Kalashala" : "Aakshara Pathashala"} · lifecycle <strong>{t?.lifecycle}</strong>
          {t?.is_demo && <> · <span className="badge badge-warn">Demo tenant (synthetic data)</span></>}
        </p>
      </PageHead>
      <TeacherDay />
      <QuickActions />
      <section aria-labelledby="kpi-h">
        <h2 id="kpi-h" className="h3">Today at a glance</h2>
        {!metrics ? <p role="status">Loading metrics…</p> : (
          <>
            <div className="kpi-grid">
              {metrics.map((m) => (
                <div className="kpi card" key={m.key}>
                  <div className="kpi-label">{m.label}</div>
                  <div className="kpi-value">{m.href && m.value !== "—" ? <Link href={m.href}>{m.value}</Link> : m.value}</div>
                  {m.note && <div className="kpi-note">{m.note}</div>}
                  <details>
                    <summary>Definition</summary>
                    <p className="small">{m.definition}</p>
                  </details>
                </div>
              ))}
            </div>
            <p className="small muted">As of {formatDateTime(asOf)} · live from the API, no cached figures.</p>
          </>
        )}
      </section>
      <section aria-labelledby="mods-h" className="card" style={{ marginTop: 24 }}>
        <h2 id="mods-h" className="h3">Your modules</h2>
        <p>{enabled} features are enabled for your institution (configuration version {caps?.config_version ?? "—"}).</p>
        <p><Link href="/app/entitlements">See modules and request changes</Link></p>
      </section>
    </>
  );
}
